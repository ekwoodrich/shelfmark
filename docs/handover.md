# Maintainer Handover

Everything a new maintainer or agent needs to pick this fork up without repeating the
research that produced it. Written 2026-12-12, after the `AA Fast Search` and metadata
de-duplication work landed and was deployed to the NAS.

This fork is **no longer a read-only mirror of upstream**. It carries local commits that
will not be sent upstream as-is (some are intentionally local behaviour, e.g. a settings
toggle and a display-only merge), so treat it as a real fork:

```
origin    git@github.com:ekwoodrich/shelfmark.git
upstream  https://github.com/calibrain/shelfmark.git
```

Local checkout: `~/projects/shelfmark` (moved out of `~/projects/public` on 2026-12-12).

## Local commits on `main`

| Commit | Subject |
| --- | --- |
| `674dddf` | feat(search): sign in for Anna's Archive searches with the donator key |
| `ec6d85e` | perf(search): fetch AA download counts with 16 connections instead of 5 |
| `048ffee` | docs: explain AA Fast Search and credit the upstream technique |
| `44115ae` | docs: add the full-target build note to AA Fast Search |
| `e80e408` | feat(search): collapse duplicate metadata results, with a report |
| `8c7afc4` | feat(search): combine reader counts across merged metadata duplicates |
| `cc4f7cb` | docs: add maintainer handover |
| `8e363fd` | feat(settings): show whether a password field has a stored value |
| `42fe01e` | docs(handover): record the password-field status change and its constraint |
| `daa0308` | fix(settings): keep the stored key's real length in the masked preview |
| `ca769e2` | feat(settings): reset a saved password deliberately, show the mask in place |
| `2bf93ca` | docs(handover): record the password reset flow and null clear semantics |

They sit on top of upstream `088de91`. Upstream moves; rebase rather than merge:

```bash
cd ~/projects/shelfmark
git fetch upstream
git rebase upstream/main
# resolve, re-run checks, then:
git push --force-with-lease origin main
```

Force-pushing the fork is acceptable — the fork's own history is disposable, only the
local commit series matters.

## Working in the repo

Python deps come from `uv` (`~/.local/bin/uv`). Node for the frontend is at
`~/.nvm/versions/node/v24.13.1/bin`.

```bash
cd ~/projects/shelfmark
export PATH="$HOME/.local/bin:$PATH"

uv run pytest tests/ -q -m "not integration and not e2e"   # full suite ~75 s
uv run ruff check shelfmark tests
uv run ruff format --check shelfmark tests
uv run basedpyright shelfmark
uv run vulture shelfmark

cd src/frontend && npm ci            # first time
npm run typecheck && npm run lint && npm run test:unit
```

**Known pre-existing test failures** in this environment: 81 failures + 21 errors, all in
`tests/bypass` and a few `tests/download` cases, caused by `seleniumbase` not being
installed in the dev venv (`No module named 'seleniumbase'`). Verified identical on a
clean worktree of `088de91`, so they are environmental, not regressions. The full-image
container does have seleniumbase.

Settings docs are generated, not hand-written:

```bash
LOG_ROOT=/tmp/opencode/shelfmark-logs CONFIG_DIR=$(mktemp -d) \
  uv run python scripts/generate_env_docs.py
```

Always regenerate with a **clean** `CONFIG_DIR`; a config directory that already has
mirrors or a release source in it leaks those values into the generated options list.

## What changed, and why

### 1. AA Fast Search (commits `674dddf`, `048ffee`, `44115ae`)

**Problem.** Anna's Archive gates `/search` behind DDoS-Guard. Shelfmark had no way to
search as a signed-in member, so every search page went to the headless-browser bypasser:
25-35 s per page, and one release list can fetch more than one page (ISBN pass, then
title/author pass, then a language-filter retry). A release page regularly took 35-45 s.

The donator key was already configured for fast downloads (`AA_DONATOR_KEY`) but was only
used to build `/dyn/api/fast_download.json` URLs — never for searching.

**Fix.** `shelfmark/release_sources/direct_download/aa_fast_search.py`:

- POSTs the key to `{mirror}/account/` and keeps the `aa_*` cookies in a dedicated
  `network.NetworkSession` (the shared session deliberately refuses cookies).
- Caches one session per mirror for 6 h, keyed by `sha256(key)[:16]` so the key is not
  held as a cache key or logged.
- On a challenge, drops the cookie, logs in once more, retries once, then gives up.
- Returns `None` for every failure — missing/rejected key, challenge, timeout, redirect
  off the mirror — and the caller runs the pre-existing bypasser path unchanged.

Wired into `annas_archive._fetch_search_table_uncached()` through `_fast_search_html()`.
Nothing else in the search path changed: same parser, same mirror rotation, same errors,
same results.

**Measured** (2026-12-12, `annas-archive.gd`, 50-row page):

| Path | Before | After |
| --- | --- | --- |
| Search page | 27-35 s bypass solve | 2-4 s signed-in fetch |
| Download counts (50) | ~10 s | ~4 s |
| Full release page | ~35-45 s | ~7-13 s |

Raw bypass timeline from the container log, for reference:

```
03:18:14 403 detected; switching to bypasser
03:18:26 Chrome browser ready (Pure CDP)     +12 s
03:18:41 Bypass successful                   +15 s  (= 27 s total)
```

**Setting:** `AA_FAST_SEARCH` (boolean, default **true**, `hidden_in_ui`). It is rendered
as a nested toggle inside the *AA Fast Downloads* item rather than its own row: the option
descriptor in `_get_fast_source_options()` carries a `nested` dict, the frontend
`OrderableListField` renders it when that item is enabled, and the value is persisted like
any other field in `plugins/download_sources.json`.

### 2. Download-count concurrency (commit `ec6d85e`)

With the page fetch fixed, the remaining cost was `inline_info` lookups, one per row.
`_DOWNLOAD_COUNT_WORKERS` went 5 → 16 in `annas_archive.py`, and the dedicated session's
pool is mounted to match (requests' default pool of 10 would discard the surplus
connections each wave). 50 rows: 11.0 s → 4.3 s. Past 16 the curve flattens.

### 3. Metadata duplicate collapsing (commits `e80e408`, `8c7afc4`)

**Problem.** The first-level metadata search showed the same book twice, one card with a
cover and one without, with different rating chips. Both opened the same AA release list.

**Finding.** Nothing was being matched: Shelfmark displayed whatever the provider returned.
Hardcover keeps one book record per edition group plus contributor duplicates. The reported
example:

```
384876  "The Much Too Promised Land"                       rating 0.0  readers 2  year -
1630341 "The Much Too Promised Land: America's Elusive..." rating 4.0  readers 1  year 2008
```

Both carry the same author. Records often differ only in whether the subtitle is folded
into the title. The release search uses title/author/ISBN, never the provider record id, so
merging is display-only and cannot change downloads or history.

**Fix.** `shelfmark/metadata_providers/duplicates.py`, applied in
`/api/metadata/search` (`shelfmark/core/metadata_routes.py`):

- Grouping uses union-find over the provider order, matching on:
  - first author key (surname + first initial); an anonymous record never merges into an
    attributed one, but two anonymous records may merge;
  - `exact` mode: identical normalized title+subtitle and years within one;
  - `with_subtitle` mode: additionally a bare title against the same title carrying its
    own subtitle, when years agree and the subtitle has no
    adaptation/volume/abridgement marker (`graphic`, `manga`, `volume`, `abridged`,
    `study guide`, `summary`, `companion`, …).
- The representative is chosen by completeness (cover, ISBN, year, rating, readers,
  publisher, description, series, language) and rebuilt with `dataclasses.replace`; provider
  cache objects are never mutated.
- Missing fields are filled from folded records. **Reader counts are summed** across the
  cluster; the rating stays with the kept record because an average cannot be summed.
- The response carries `dedupe: {mode, removed, before, after}`; the API accepts
  `?dedupe=off` for a single request (used by the UI's "Show all results" button).

**Setting:** `METADATA_DEDUPE_MODE` (select, default **`exact`**, user-overridable) in the
*Search Mode* tab, shown only in Universal mode. Options: `exact`, `with_subtitle`, `off`.
The NAS currently stores `with_subtitle` for testing; a fresh install or settings reset
falls back to `exact`.

**UI report.** `ResultsSection` renders a note under the cards only when that search
actually merged something: *"N duplicate results merged into M titles — X results would
have been shown without merging"* plus a **Show all results** button. The button re-runs the
search with `?dedupe=off`, does not change the setting, and the next search uses the setting
again. Counts accumulate across *Load more* pages.

**Tested behaviour on live data** (`with_subtitle`): Much Too Promised Land 2→1, Great
Gatsby 25→19, Sapiens 25→21, Dune 25→23, 1984 25→25 (manga/adaptations left alone).

### 4. Password fields show their stored state (commits `8e363fd`, `daa0308`, `ca769e2`)

**Problem reported.** The Account Donator Key field always rendered blank, even with a key
configured and in use. There was no way to tell "saved" from "missing" without digging into
`/config`, which led to re-entering a key that was already there.

**Finding — not a bug, but the payload was under-specified.** `serialize_field()` replaced
every `PasswordField` value with `""`, deliberately, so secrets are never echoed to the
browser. A masking convention already existed (`SECRET_PLACEHOLDER = "********"`, an eye
button that fetches the value through a reveal endpoint) but only per-user override
payloads (`/api/admin/users/...`, `SelfSettingsModal`) use it; the main settings tab sent
nothing but the empty string. So the UI had no state to show.

**Fix.** Still no secret leaves the server, but the field now carries two extra values:

- `hasStoredValue: bool`
- `maskedValue: "75Tf•••••••••••••••••••••vsRS"` — `_mask_secret_preview()` in
  `settings_registry.py`: first and last four characters for values longer than 12, with
  one bullet per hidden character so the preview keeps the secret's real length (an AA key
  is a fixed length, so this reveals nothing that is not already public and makes the
  "is this my key?" check easier). Values of 9-12 characters show two and two, and eight or
  fewer are dots only.

**UI behaviour (`PasswordField.tsx`).**

- A stored value renders as the **read-only masked excerpt inside the input** — not a
  placeholder — so state and key excerpt are both visible without offering an edit path.
  Editing takes either typing over it or pressing Reset.
- A green **Saved** chip (or **Set by ENV**) sits under the field, with a **Reset** chip
  beside it. Reset asks for confirmation inline (**Confirm reset** / **Cancel**) before
  clearing; confirmation is a second click, not a modal.
- Reset marks the field cleared (`null` in the form). The input becomes editable and empty,
  a zinc **Not set** chip appears with "The saved value is removed when you save", and the
  clear only happens when the tab is saved.
- Typing a replacement shows a sky **Replacing** chip, "Saves when you press Save".
- The eye button only renders when it can do something (a reveal handler exists, a value
  was revealed, or the user typed text).

**Clear semantics (backend).** `update_settings()` now interprets a `null` value for a
`PasswordField` as an explicit clear and stores `""`; an empty string still means "keep what
is stored", and untouched fields are still left out of the payload entirely
(`useSettings.saveTab` skips `undefined`/`""` but now sends `null`). Verified end-to-end
against a scratch copy of `/config`: `null` → stored key becomes `""` and the field reports
`hasStoredValue: false`; the real key was untouched during testing.

Global settings still have no "reveal the whole secret" path — the masked preview is the
verification affordance by design. Per-user override sections keep their reveal endpoint and
do not offer Reset (null is guarded out there).

## Settings added by this fork

| Key | Type | Default | Lives in | Notes |
| --- | --- | --- | --- | --- |
| `AA_FAST_SEARCH` | boolean | `true` | `/config/plugins/download_sources.json` | hidden field; nested toggle in the UI |
| `METADATA_DEDUPE_MODE` | select | `exact` | `/config/settings.json` | `search_mode` tab; universal mode only |

Both are documented in `docs/environment-variables.md` (generated) and
`docs/aa-fast-search.md` (hand-written).

## NAS deployment (`storage-dxp`, 10.0.0.118)

- Compose: `/volume2/docker/shelfmark/docker-compose.yaml`
- Image: `shelfmark:aa-fast-search` — **local build, not in a registry**
- Config volume: `/volume2/Storage_SSD/Books/Calibre/Shelfmark` → `/config`
- Bookdrop: `/volume2/Storage_SSD/Books/Bookdrop` → `/books`
- Port: `8084`, endpoint `http://10.0.0.118:8084`

### Build

```bash
cd ~/projects/shelfmark
docker build --target shelfmark -t shelfmark:aa-fast-search -f Dockerfile .
```

**The `--target` is mandatory.** The Dockerfile's *last* stage is `shelfmark-lite`, so a
plain `docker build .` produces the variant **without** the internal bypasser and bakes
`ENV USING_EXTERNAL_BYPASSER=true` into the image. That image rewrites
`plugins/cloudflare_bypass.json` to point at `http://flaresolverr:8191` on every start,
which this container cannot resolve — searches then fail whenever the fast path falls back.
This mistake was actually shipped once and rolled back the same day; `/tmp/opencode/deploy-shelfmark-fast-search.sh`
(easily recreated) aborts if the image carries that env var.

Full image ≈ 816 MB, build ≈ 10-15 min cold, ~3 min with cached layers.

### Deploy

```bash
docker save shelfmark:aa-fast-search | gzip -1 | ssh nas 'gunzip | docker load'
ssh nas "cd /volume2/docker/shelfmark && docker compose up -d"
```

Do **not** run `docker compose pull` for this project: the image exists only locally.

### Verify after deploy

```bash
ssh nas 'docker ps --filter name=^shelfmark$ --format "{{.Image}} | {{.Status}}"'
ssh nas 'curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8084/'

# real search through the app's own code, from inside the container
ssh nas 'docker exec -i shelfmark python -' <<'PY'
import time
from shelfmark.release_sources.direct_download import annas_archive as aa
from shelfmark.download import network
url = (f"{network.get_aa_base_url()}/search?index=&page=1&display=table"
       "&acc=aa_download&acc=external_download&ext=epub&ext=mobi&ext=azw3&q=The%20Hobbit")
t = time.time(); html, table = aa._fetch_search_table(url, network.AAMirrorSelector())
print(f"{time.time()-t:5.2f}s rows={len(table.find_all('tr'))-1 if table is not None else 0}")
PY
```

Expected: ~2-4 s, ~49 rows, and `AA fast search: signed in with the donator key` in
`docker logs shelfmark`.

Note `docker exec ... bash -lc 'python ...'` resets `PATH` and picks the system Python
(no seleniumbase). Use `docker exec shelfmark python ...` bare, or
`/app/.venv/bin/python`, when checking the bypasser.

### Rollback

Upstream image `ghcr.io/calibrain/shelfmark:v1.8.0` (811 MB) is still on the NAS, plus a
v1.6.1 image archive and `/config` tarball in
`/volume2/docker/shelfmark/backup-20261211-184248/`. Compose backups from each switch are
in `backup-20261212-*`. Point `image:` back at `ghcr.io/calibrain/shelfmark:v1.8.0` and
`docker compose up -d`.

## Research that should not be repeated

### The reference implementation

[bitesized/annas-archive-api](https://github.com/bitesized/annas-archive-api) (Node,
Express + cheerio) is a self-contained AA search API + fast-download proxy. Its `search`
signs in exactly the same way before scraping, caches the cookie for 6 h per key+mirror,
detects the `?check=1` challenge, re-logs in once, and fans out `inline_info` with 10
concurrent requests. Our Python implementation follows that design; credit is in the module
docstring and `docs/aa-fast-search.md`.

A local clone existed at `~/projects/public/annas-archive-api` during the investigation
(reference only, `npm install` run there). Useful if you want to compare behaviour, but
shelfmark no longer depends on it.

### Anna's Archive behaviour observed (2026-12-12)

- Anonymous `/search` → 302 to `?check=1`; following it yields the DDoS-Guard page.
- With a valid donator key: `POST /account/` → 302 + `aa_*` cookies; the same search URL
  then returns the full results table in ~2-4 s.
- A wrong key returns 200 with no cookie (not an error status) — failure must be detected
  by the absence of `aa_*` cookies.
- Cookies are per mirror host; log in separately for `.gd`, `.gl`, `.pk`.
- `inline_info` is cheap per request (~0.1-1 s) but serial latency adds up; concurrency is
  what matters. Values come back as JSON, one document per md5.
- AA throttles aggressively after a few hundred requests from one IP (it was observed
  during this work: page fetch 2 s → 11 s, counts 4 s → 22 s). Throttling affects the
  control implementation too (the Node API also slowed from ~3 s to 6.5 s), so do not
  chase a code regression when everything is uniformly slow — wait and re-measure.

### Metadata providers

`search_paginated()` is the only entry point the route uses. Hardcover's Typesense
documents do **not** carry a provider-native "same work" id, which is why matching is
title/author/year based. `get_book(provider_id)` is used by the details modal, so the
representative chosen by the merge must be a real provider id (it always is).

## Gotchas and workarounds

- **Dockerfile last stage is `shelfmark-lite`** — see build above.
- **`USING_EXTERNAL_BYPASSER=true` in an image flips the saved config at startup.**
  `sync_env_to_config()` treats env-backed settings as authoritative and rewrites
  `plugins/cloudflare_bypass.json`. After the lite-image incident the value was restored to
  `false` and verified to survive restarts with the full image.
- **No `docker compose pull`.** The image is local; a pull fails.
- **AA donor key location:** `/config/plugins/download_sources.json` → `AA_DONATOR_KEY`.
  Never commit it; it was only used interactively for testing.
- **The settings UI needs a logged-in session.** For backend checks, call the module in the
  container as in the verify snippet; the route itself is covered by
  `tests/core/test_metadata_dedupe_route.py` with a stub provider.
- **Local dev venv does not move with the repo.** `~/projects/shelfmark` was relocated from
  `~/projects/public/shelfmark`; its `.venv` (absolute shebangs) was deleted, so the first
  `uv run` recreates it.
- **Generated docs pick up local config.** Always regenerate with a clean `CONFIG_DIR`.
- **Password-field payloads.** Global settings send `value: ""` plus `hasStoredValue` and
  `maskedValue`; per-user override payloads send `SECRET_PLACEHOLDER` instead. Both mean
  "a value is stored"; untouched fields are skipped on save. `null` is reserved for the
  UI's Reset and is the only way to clear a stored password through `update_settings`.
  Do not start echoing real secrets into either path to fix a display problem — extend the
  preview or add an explicit reveal endpoint instead.

## Where things live

| Path | What |
| --- | --- |
| `shelfmark/release_sources/direct_download/aa_fast_search.py` | signed-in AA session + fetch |
| `shelfmark/release_sources/direct_download/annas_archive.py` | search, parser, mirror rotation, count fan-out |
| `shelfmark/metadata_providers/duplicates.py` | metadata work matching + merge |
| `shelfmark/core/metadata_routes.py` | `/api/metadata/search`, `dedupe` response + override |
| `shelfmark/config/settings.py` | `AA_FAST_SEARCH`, `METADATA_DEDUPE_MODE`, nested option descriptor |
| `src/frontend/src/components/settings/fields/OrderableListField.tsx` | nested toggle rendering |
| `src/frontend/src/components/settings/fields/PasswordField.tsx` | stored-secret status chip, masked placeholder, reveal button |
| `src/frontend/src/hooks/useSearch.ts` | dedupe summary state, `showAllDuplicates` |
| `src/frontend/src/components/ResultsSection.tsx` | merge report + button |
| `tests/direct_download/test_aa_fast_search.py` | fast-search unit + integration tests |
| `tests/metadata/test_duplicate_works.py` | merge rules, representative, reader summing |
| `tests/core/test_metadata_dedupe_route.py` | route mode/override/report |
| `tests/core/test_password_field_values.py` | password payload: empty value, presence flag, mask preview |
| `docs/aa-fast-search.md` | user-facing explanation of the fast path |

## Suggested next work

- **Merge across pages.** De-duplication is per page, so the same work on page 1 and page 2
  still appears twice. Fixing it needs either an over-fetch + trim per page or a small
  client-side seen-set carried across `loadMore`.
- **Cross-provider merging.** Only one metadata provider is configured today. If more are
  enabled, the comparison would need provider-aware author normalisation.
- **Rating aggregation.** Readers are summed; a combined rating would need a weighted
  average and the rating/ratings-count pair parsed from `DisplayField.value`
  (`"4.2 (2,590)"`).
- **Upstream the AA Fast Search idea.** It is arguably an upstream bug that the donator key
  is used for downloads but not searches. A PR would need the toggle removed or defaulted,
  since upstream may not want a nested option in the source list.
- **Test the fallback path periodically.** The fast path hides bypasser breakage; the lite
  image incident only surfaced because a challenge forced a fallback. Occasional manual
  check: unset `AA_FAST_SEARCH`, search, confirm the internal bypasser still solves.
