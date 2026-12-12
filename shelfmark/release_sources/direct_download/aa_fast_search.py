"""Signed-in Anna's Archive search.

Anna's Archive puts /search behind a DDoS-Guard challenge that a plain HTTP client cannot
clear, so Shelfmark falls back to a headless-browser solve: 25-35 s per search page, and
more than one page per book. A signed-in member session never sees the challenge - the
donator key from Settings is exchanged for an ``aa_*`` session cookie on
``POST /account/``, and the same search URL then answers with the results table in a
couple of seconds.

This module owns that exchange: it keeps the cookie for a few hours per mirror, re-logs in
once when a cached cookie stops being accepted, and returns ``None`` for every failure so
the caller can fall back to the existing bypasser path. Search results must never depend
on this optimisation succeeding.

The technique is taken from bitesized/annas-archive-api
(https://github.com/bitesized/annas-archive-api), which signs in the same way before
scraping a search page; this is a Python implementation of that idea wired into
Shelfmark's mirror rotation, parser and bypasser fallback.
"""

from __future__ import annotations

import hashlib
import time
from http import HTTPStatus
from urllib.parse import urlparse

import requests

from shelfmark.bypass.challenge import challenge_marker
from shelfmark.core.logger import setup_logger
from shelfmark.download import network

try:
    from gevent.lock import RLock as _RLock
except ImportError:
    from threading import RLock as _RLock

logger = setup_logger(__name__)

# Same browser-ish headers the rest of the scrapers present. AA answers a bare
# python-requests UA with a challenge even for a signed-in session.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.5",
}

# A session cookie is good for hours upstream; re-logging in every search would just add
# a round trip. Expiry is really handled by a challenge on the search itself.
SESSION_TTL_SECONDS = 6 * 60 * 60

# A rejected key is remembered briefly so a wrong key does not cost a login attempt - and
# the bypass fallback's delay - on every single search.
FAILED_TTL_SECONDS = 60

_LOGIN_TIMEOUT = (5, 20)
_SEARCH_TIMEOUT = (5, 25)

# Two attempts: the first with the cached cookie (or a fresh login), the second only after
# a challenge has invalidated it. More than that is a wall, and the bypasser is better.
_MAX_ATTEMPTS = 2

_cache: dict[str, tuple[float, float, network.NetworkSession | None]] = {}
_cache_lock = _RLock()


def _origin(url: str) -> str:
    """Scheme and host of ``url``; the unit a session cookie belongs to."""
    parts = urlparse(url)
    return f"{parts.scheme}://{parts.netloc}"


def _cache_key(origin: str, key: str) -> str:
    """Cache id for one mirror and one key without holding the key in memory."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"{origin}|{digest}"


def _new_session() -> network.NetworkSession:
    """Build the cookie-keeping session. A module attribute so tests can swap it."""
    return network.NetworkSession()


def _has_session_cookie(session: network.NetworkSession) -> bool:
    return any(cookie.name.startswith("aa_") for cookie in session.cookies)


def _login(session: network.NetworkSession, origin: str, key: str) -> bool:
    """Exchange the account secret key for a session cookie.

    AA answers a correct key with a 302 and one or more ``aa_*`` cookies; a wrong key
    returns the login form with no cookie, and a bot check answers without one too. Both
    are reported the same way here - the caller cannot act on the difference, and the
    bypasser fallback handles either.
    """
    try:
        session.post(
            f"{origin}/account/",
            data={"key": key},
            headers=_HEADERS,
            timeout=_LOGIN_TIMEOUT,
            allow_redirects=False,
        )
    except requests.exceptions.RequestException as e:
        logger.debug("AA fast search: login request failed (%s): %s", origin, e)
        return False
    return _has_session_cookie(session)


def _session_for(origin: str, key: str, *, force: bool = False) -> network.NetworkSession | None:
    """Cached signed-in session for this mirror, logging in when needed.

    ``force`` discards a cached session after it has been challenged so the next call
    starts from a fresh login rather than replaying a dead cookie.
    """
    cache_key = _cache_key(origin, key)
    now = time.monotonic()

    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None and not force:
            created, ttl, session = cached
            if now - created < ttl:
                return session
            _cache.pop(cache_key, None)

    session = _new_session()
    if not _login(session, origin, key):
        logger.info("AA fast search: could not sign in for %s; using the bypass path", origin)
        with _cache_lock:
            # ttl doubles as "remember the failure until then"; the session itself is None.
            _cache[cache_key] = (now, FAILED_TTL_SECONDS, None)
        return None

    logger.info("AA fast search: signed in with the donator key for %s", origin)
    with _cache_lock:
        _cache[cache_key] = (now, SESSION_TTL_SECONDS, session)
    return session


def _invalidate(origin: str, key: str) -> None:
    """Forget a session that stopped being accepted."""
    with _cache_lock:
        _cache.pop(_cache_key(origin, key), None)


def _looks_like_results(html: str) -> bool:
    """Whether the page carries what the caller parses: a table or AA's empty answer."""
    return "<table" in html or "No files found." in html


def fetch_html(url: str, key: str) -> str | None:
    """Fetch one search page as a signed-in member.

    Returns the page only when it is a real results answer. Any other outcome - no key,
    a rejected key, a challenge, a network error, a redirect off the mirror - returns
    ``None`` so the caller falls back to the bypasser it already used before this
    optimisation existed.
    """
    if not key:
        return None

    origin = _origin(url)
    if not origin or not origin.startswith("https://"):
        return None

    for attempt in range(_MAX_ATTEMPTS):
        session = _session_for(origin, key, force=attempt > 0)
        if session is None:
            return None

        try:
            response = session.get(
                url,
                headers=_HEADERS,
                timeout=_SEARCH_TIMEOUT,
                allow_redirects=True,
            )
        except requests.exceptions.RequestException as e:
            logger.debug("AA fast search: request failed (%s): %s", origin, e)
            _invalidate(origin, key)
            return None

        html = response.text or ""
        final_origin = _origin(response.url)

        if (
            response.status_code == HTTPStatus.OK
            and final_origin == origin
            and challenge_marker(html) is None
            and _looks_like_results(html)
        ):
            return html

        # A cookie AA no longer accepts looks like a redirect to `?check=1` and a
        # challenge page, i.e. being logged out. Drop it and sign in again once.
        logger.debug(
            "AA fast search: unusable answer from %s (status=%s, final=%s, challenge=%s)",
            origin,
            response.status_code,
            final_origin,
            challenge_marker(html),
        )
        _invalidate(origin, key)

    logger.info("AA fast search: anonymous-fallback after challenge for %s", origin)
    return None


def reset_cache() -> None:
    """Drop every cached session. Used by tests and after a donator key change."""
    with _cache_lock:
        _cache.clear()
