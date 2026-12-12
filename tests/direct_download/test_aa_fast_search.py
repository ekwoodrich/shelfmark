"""Signed-in Anna's Archive search: key -> session cookie, with a safe fallback.

The donator key buys a member session, and a member session is not challenged. That is
the whole optimisation: a search page that otherwise costs a 25-35 s browser solve
answers in a couple of seconds. Every failure has to end in `None` so the caller runs the
bypass path exactly as it did before.
"""

import pytest
from bs4.element import Tag

from shelfmark.core import search_deadline
from shelfmark.release_sources.direct_download import aa_fast_search as fast
from shelfmark.release_sources.direct_download import annas_archive as aa

SEARCH_URL = "https://annas-archive.gd/search?q=dune"
RESULTS = "<html><body><main><table><tbody></tbody></table></main></body></html>"
CHALLENGE = "<html><head><title>Just a moment...</title></head><body>ddos-guard</body></html>"


@pytest.fixture(autouse=True)
def _clean_state():
    fast.reset_cache()
    token = search_deadline._current.set(None)
    yield
    search_deadline._current.reset(token)
    fast.reset_cache()


class _Cookie:
    def __init__(self, name: str):
        self.name = name


class _Response:
    def __init__(self, *, status: int = 200, text: str = "", url: str = SEARCH_URL):
        self.status_code = status
        self.text = text
        self.url = url


class _Session:
    """Minimal stand-in for network.NetworkSession."""

    def __init__(
        self, *, login_cookie: bool = True, search_responses: list[_Response] | None = None
    ):
        self.login_cookie = login_cookie
        self.search_responses = list(search_responses or [])
        self.cookies: list[_Cookie] = []
        self.logins = 0
        self.gets: list[str] = []

    def post(self, url, **_kwargs):
        self.logins += 1
        if self.login_cookie:
            self.cookies = [_Cookie("aa_account_id2"), _Cookie("__ddg1_")]
        return _Response(status=302, url=url)

    def get(self, url, **_kwargs):
        self.gets.append(url)
        if not self.search_responses:
            return _Response(text=RESULTS, url=url)
        return self.search_responses.pop(0)


def _install(session_factory, monkeypatch) -> None:
    monkeypatch.setattr(fast, "_new_session", lambda: session_factory())


def test_signed_in_fetch_returns_results_and_reuses_the_session(monkeypatch):
    sessions: list[_Session] = []

    def _factory() -> _Session:
        session = _Session()
        sessions.append(session)
        return session

    _install(_factory, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") == RESULTS
    assert fast.fetch_html(SEARCH_URL, "key") == RESULTS

    assert len(sessions) == 1, "the second search must reuse the cookie, not log in again"
    assert sessions[0].logins == 1


def test_challenge_replaces_the_cookie_and_retries_once(monkeypatch):
    session = _Session(
        search_responses=[_Response(text=CHALLENGE), _Response(text=RESULTS)],
    )
    _install(lambda: session, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") == RESULTS
    assert session.logins == 2, "a challenged cookie is dropped and replaced once"


def test_persistent_challenge_returns_none_so_the_caller_falls_back(monkeypatch):
    session = _Session(search_responses=[_Response(text=CHALLENGE), _Response(text=CHALLENGE)])
    _install(lambda: session, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") is None
    assert len(session.gets) == 2


def test_rejected_key_returns_none_without_searching(monkeypatch):
    session = _Session(login_cookie=False)
    _install(lambda: session, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") is None
    assert session.gets == []


def test_missing_key_does_nothing(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(fast, "_new_session", lambda: calls.append("session"))

    assert fast.fetch_html(SEARCH_URL, "") is None
    assert calls == []


def test_page_without_results_table_is_not_treated_as_an_answer(monkeypatch):
    session = _Session(search_responses=[_Response(text="<html>parked domain</html>")] * 2)
    _install(lambda: session, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") is None


def test_redirect_off_the_mirror_is_not_an_answer(monkeypatch):
    other = "https://annas-archive.pk/search?q=dune"
    session = _Session(search_responses=[_Response(text=RESULTS, url=other)] * 2)
    _install(lambda: session, monkeypatch)

    assert fast.fetch_html(SEARCH_URL, "key") is None


# --- integration with the search fetch ------------------------------------------------


class _Selector:
    current_base = "https://annas-archive.gd"
    last_failure = None

    def rewrite(self, url: str) -> str:
        return url

    def next_mirror_or_rotate_dns(self, *, fatal: bool = False, reason: str = ""):
        return None, "exhausted"


def _settings(monkeypatch, **values) -> None:
    monkeypatch.setattr(
        aa.config,
        "get",
        lambda key, default=None: values.get(key, default),
    )


def test_fast_search_answers_before_the_bypasser_runs(monkeypatch):
    _settings(monkeypatch, AA_FAST_SEARCH=True, AA_DONATOR_KEY="key")
    bypass_calls: list[str] = []
    monkeypatch.setattr(
        aa.downloader,
        "html_get_page",
        lambda url, **_kwargs: bypass_calls.append(url) or "",
    )
    monkeypatch.setattr(fast, "fetch_html", lambda url, key: RESULTS)

    html, table = aa._fetch_search_table_uncached(SEARCH_URL, _Selector())

    assert isinstance(table, Tag)
    assert html == RESULTS
    assert bypass_calls == [], "the signed-in answer must not pay for a bypass"


def test_fast_search_failure_falls_back_to_the_bypasser(monkeypatch):
    _settings(monkeypatch, AA_FAST_SEARCH=True, AA_DONATOR_KEY="key")
    monkeypatch.setattr(fast, "fetch_html", lambda url, key: None)
    bypass_calls: list[str] = []
    monkeypatch.setattr(
        aa.downloader,
        "html_get_page",
        lambda url, **_kwargs: bypass_calls.append(url) or (RESULTS, url),
    )
    monkeypatch.setattr(aa.network, "get_available_aa_urls", lambda: ["https://annas-archive.gd"])

    html, table = aa._fetch_search_table_uncached(SEARCH_URL, _Selector())

    assert bypass_calls == [SEARCH_URL]
    assert html == RESULTS
    assert table is not None


def test_setting_off_keeps_the_existing_path(monkeypatch):
    _settings(monkeypatch, AA_FAST_SEARCH=False, AA_DONATOR_KEY="key")
    called: list[str] = []
    monkeypatch.setattr(fast, "fetch_html", lambda url, key: called.append(url) or RESULTS)
    monkeypatch.setattr(
        aa.downloader,
        "html_get_page",
        lambda url, **_kwargs: (RESULTS, url),
    )
    monkeypatch.setattr(aa.network, "get_available_aa_urls", lambda: ["https://annas-archive.gd"])

    aa._fetch_search_table_uncached(SEARCH_URL, _Selector())

    assert called == [], "an unchecked toggle must not touch the member path"


def test_no_donator_key_keeps_the_existing_path(monkeypatch):
    _settings(monkeypatch, AA_FAST_SEARCH=True, AA_DONATOR_KEY="")
    called: list[str] = []
    monkeypatch.setattr(fast, "fetch_html", lambda url, key: called.append(url) or RESULTS)
    monkeypatch.setattr(
        aa.downloader,
        "html_get_page",
        lambda url, **_kwargs: (RESULTS, url),
    )
    monkeypatch.setattr(aa.network, "get_available_aa_urls", lambda: ["https://annas-archive.gd"])

    aa._fetch_search_table_uncached(SEARCH_URL, _Selector())

    assert called == []


def test_options_expose_the_nested_toggle_with_the_donator_key_state(monkeypatch):
    from shelfmark.config.settings import _get_fast_source_options

    def _fake_get(key: str, default=None, user_id=None):
        del user_id
        return {"AA_DONATOR_KEY": "key"}.get(key, default)

    monkeypatch.setattr("shelfmark.core.config.config.get", _fake_get)
    monkeypatch.setattr("shelfmark.core.mirrors.has_aa_mirror_configuration", lambda: True)
    monkeypatch.setattr("shelfmark.core.mirrors.has_libgen_mirror_configuration", lambda: True)

    options = {option["id"]: option for option in _get_fast_source_options()}
    nested = options["aa-fast"]["nested"]

    assert nested["key"] == "AA_FAST_SEARCH"
    assert nested["disabled"] is False

    def _no_key(key: str, default=None, user_id=None):
        del user_id
        return {"AA_DONATOR_KEY": ""}.get(key, default)

    monkeypatch.setattr("shelfmark.core.config.config.get", _no_key)
    nested = {option["id"]: option for option in _get_fast_source_options()}["aa-fast"]["nested"]

    assert nested["disabled"] is True
    assert nested["disabledReason"] == "Requires Donator Key"


def test_fast_search_setting_is_registered_but_hidden():
    from shelfmark.config.settings import download_source_settings

    fields = {field.key: field for field in download_source_settings()}
    field = fields["AA_FAST_SEARCH"]

    assert field.hidden_in_ui is True
    assert field.default is True
