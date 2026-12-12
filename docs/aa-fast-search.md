# AA Fast Search

Anna's Archive puts `/search` behind a DDoS-Guard challenge. Shelfmark's normal
answer is a headless-browser solve, which works, but costs roughly 25-35 seconds per
search page — and loading one book's releases can fetch more than one page (the ISBN
pass, then the title/author pass, then a language-filter retry). Table rows load
afterwards, so a single release list often took 35-45 seconds.

A **signed-in member session is not challenged at all**. The same search URL answers
with the results table in a couple of seconds. Shelfmark already stores an Anna's
Archive donator key (Settings → Download Sources → *AA Account Donator Key*) for fast
downloads; AA Fast Search uses that same key for search.

## What it does

1. `POST /account/` with the donator key, which returns one or more `aa_*` session
   cookies.
2. Fetches the search page with that cookie. The response is the normal AA results
   page, so parsing, filters, sorting, download counts, history and the release modal
   are unchanged.
3. Keeps the cookie for 6 hours, per mirror. The key itself is never stored by this
   path — the cache is keyed by a SHA-256 prefix of it.
4. On a challenge (an expired cookie looks exactly like being logged out), drops the
   cookie, signs in again once, and retries.

## Fallback

Everything about AA Fast Search is optional. Any failure — no key, rejected/expired
key, a challenge that survives the retry, a network error, a redirect off the mirror —
returns no page and Shelfmark runs the existing bypasser path exactly as it did before.
Results never depend on this optimisation working. When it fails you get the old
behaviour, just slower.

## The setting

Settings → Download Sources → *Fast downloads* → **AA Fast Downloads** contains a
nested **AA Fast Search** toggle:

- It appears only while *AA Fast Downloads* is enabled.
- It is locked with "Requires Donator Key" until a key is saved.
- It is on by default. Uncheck it to keep the old search path; the value is stored as
  `AA_FAST_SEARCH` in `plugins/download_sources.json`, so it survives restarts and is
  overridable per user like any other setting.

## Measured

Against `annas-archive.gd`, 50-row release page, cold:

| | Before | After |
|---|---|---|
| Search page | 27-35 s browser solve, repeated per variant | 2-4 s signed-in fetch |
| Download counts (50 rows) | ~10 s | ~4 s (16 connections) |
| Total | ~35-45 s | ~7-13 s |

Download counts are cached for five minutes per md5, so reopening the same list is
immediate. If a lookup fails the count is simply blank, as before.

## Credit

The cookie-instead-of-bypasser technique comes from
[bitesized/annas-archive-api](https://github.com/bitesized/annas-archive-api), a small
Node service that scrapes AA search results and proxies fast downloads. Its `search`
path signs in the same way before scraping; Shelfmark's version is a Python
implementation of that idea, adapted to the existing mirror rotation, parser and
bypasser fallback.

## See also

- [Environment Variables](environment-variables.md) — `AA_DONATOR_KEY`, `AA_FAST_SEARCH`
- [Browser Sandbox](browser-sandbox.md) — the bypasser this path usually avoids
- [Troubleshooting](troubleshooting.md)

## Building a local image

When building this fork yourself, name the full target:

```bash
docker build --target shelfmark -t shelfmark:aa-fast-search .
```

The last stage in the `Dockerfile` is `shelfmark-lite`, so a plain `docker build .`
produces the variant without the internal bypasser, with
`USING_EXTERNAL_BYPASSER=true` baked in. That is not the image this path should fall
back into: with no reachable FlareSolverr, a challenged search then fails instead of
solving. Verify with
`docker image inspect shelfmark:aa-fast-search --format '{{.Config.Env}}'` — no
`USING_EXTERNAL_BYPASSER` entry means the right one.
