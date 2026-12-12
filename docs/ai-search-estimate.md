# AI-Assisted Search Selection — Size and Cost Estimate

**Status: analysis only.** Nothing described here is implemented. This exists to size a
possible feature (queue "hamilton by ron chernow" and have a model pick the metadata result
and the download file) before any design decisions are made.

Measured 2026-12-12 against the deployed instance (`storage-dxp`), provider Hardcover,
duplicate collapsing on (`with_subtitle` — the mode saved at the time; `exact` would change
the counts slightly, not the order of magnitude).

## The intended flow, for context

1. User enqueues a natural-language request.
2. System runs the normal metadata search and sends the candidate list to a model; the
   model returns the index of the best match, a confidence, and a short reason — or an
   explicit "ambiguous / not found".
3. System runs the normal direct-download search for the chosen book and sends that list to
   the model; the model returns the md5 (or format/edition) to download — or abstains.
4. The download proceeds like any manual selection; failures surface as an error the user
   can see, rather than a wrong book silently downloaded.

That is **two model calls per successful book** (one per step) plus an optional third for
low-confidence or retry cases.

## What the two lists actually cost to serialise

Metadata search (first level):

| Query | Results (after de-dupe) | Full API payload (`asdict`, incl. covers/descriptions) | Trimmed AI schema, description cut to 300 chars | Trimmed, no description |
| --- | --- | --- | --- | --- |
| `structure of scientific revolutions` (typical) | 6 | 5,539 chars | **2,287 chars** | 1,816 chars |
| `alexander hamilton` (large) | 25 | 27,774 chars | **10,477 chars** | 6,804 chars |

Direct-download list (Anna's Archive rows for the selected book):

| Book | Rows | Trimmed rows (title, author, publisher, year, lang, format, size, downloads, md5) | Raw `BrowseRecord` rows |
| --- | --- | --- | --- |
| Kuhn, *Structure of Scientific Revolutions* | 30 | **10,641 chars** | — |
| Chernow, *Alexander Hamilton* (2004) | 42 | **10,731 chars** | 28,465 chars |

Rows dominate on long publisher/author strings, so 30 rows and 42 rows land within 1% of
each other. Format mix for Kuhn: 17 epub / 6 mobi / 4 djvu / 2 azw3 / 1 fb2; Chernow: 29
epub / 7 mobi / 6 azw3.

Full payloads are shown only to make the trimming effect visible: the trimmed schema is
**~2.4× smaller for metadata and ~2.6× smaller for downloads**, before any truncation of
descriptions.

## What would be sent (proposed minimum)

Metadata candidates — one object per result:

```json
[
 {
  "i": 1,
  "title": "The Structure of Scientific Revolutions",
  "subtitle": "50th Anniversary Edition",
  "authors": ["Thomas S. Kuhn"],
  "year": 1962,
  "publisher": null,
  "isbn13": null,
  "isbn10": null,
  "series": null,
  "lang": null,
  "rating": "4.0 (113)",
  "readers": "577",
  "pages": null,
  "description": "A classic work on the history and philosophy of science, first published in 1962 and revised in 1970. ..."
 },
 {
  "i": 3,
  "title": "SUMMARY - The Structure of Scientific Revolutions by Thomas S. Kuhn",
  "authors": ["Shortcut Edition"],
  "year": null,
  "rating": "0.0",
  "readers": "2"
 }
]
```

Download candidates — one object per row:

```json
{"i": 2, "title": "Alexander Hamilton", "author": "Ron Chernow",
 "publisher": "Penguin Publishing Group, 2004", "year": "2004", "language": "en",
 "format": "epub", "size": "1.9MB", "downloads": "1986",
 "md5": "32b9cb228152bb488cd9fdfef517583d"}
```

Signals worth including, and why:

| Step | Field | What it buys |
| --- | --- | --- |
| Metadata | subtitle | separates anniversary/illustrated/abridged/study-guide variants |
| Metadata | year + publisher | distinguishes editions; both visible today |
| Metadata | ISBN-10/13 | exact identity when the provider has one (often missing in Hardcover search docs) |
| Metadata | pages, language, series | supports/denies an edition match |
| Metadata | rating, readers | canonical record vs stray duplicate |
| Metadata | description snippet (≤300 chars) | tells a real edition from a summary/companion; costs ~25% of payload |
| Downloads | format, size | size outliers expose bad scans or "summary" uploads (0.2 MB epub vs 1.9 MB) |
| Downloads | publisher, year | match against the selected edition |
| Downloads | language | filters the wrong-language upload |
| Downloads | downloads count | weak popularity/quality proxy (already loaded for the cards) |
| Downloads | title/author as printed | exact vs near-match; `SUMMARY OF…` markers |
| Downloads | md5 | the value the download step needs back |

Deliberately excluded: cover image URLs (vision would multiply cost by two orders of
magnitude), distant file paths (noisy), and full descriptions. A server-side
pre-computation (normalised title/author similarity, year delta) could replace the
description snippet and cut another ~20-25%.

## Token conversion used here

Character counts are exact from the live payloads; tokens are **estimated at 4 chars per
token**, which is the usual working figure for English JSON. JSON with many short values and
punctuation tokenises a little worse, so **÷3.5 is the pessimistic bound (+14%)**. All
prices below use ÷4.

| Payload | Chars | Tokens (÷4) |
| --- | --- | --- |
| Metadata, typical (6) | 2,287 | ~572 |
| Metadata, large (25) | 10,477 | ~2,619 |
| Metadata, extreme (40 results, extrapolated ~419 chars/result) | 16,763 | ~4,191 |
| Downloads, typical (30 rows) | 10,641 | ~2,660 |
| Downloads, large (42 rows) | 10,731 | ~2,683 |
| Metadata full API payload, large | 27,774 | ~6,944 |
| Downloads raw rows, large | 28,465 | ~7,116 |

## Draft prompts (not tuned, just sized)

System prompt, used for both steps (~250-300 tokens):

> You pick the single best match from a candidate list. The user wants the specific work
> named in their request, not a summary, study guide, anthology, adaptation, abridged or
> illustrated edition, or a different book by the same author. Prefer the edition that
> matches title, author, subtitle, year, publisher and ISBN. When two candidates are
> equally plausible, or the request names a work that does not appear, answer with
> `"choice": null` and say why in `reason`. Never guess. Reply with JSON only:
> `{"choice": <i or null>, "confidence": <0-1>, "reason": "<short>"}`.

User wrapper (~50 tokens plus the candidate JSON):

> Request: "hamilton by ron chernow". Step: metadata. Candidates: `[...]`.

Output is ~60-100 tokens of JSON (index, confidence, one short sentence).

**Prompt overhead per call: ~600 input tokens, ~80 output tokens.** Even the largest list
here is smaller than the fixed prompt on a typical call.

## Sizes per scenario, including prompt overhead

| Scenario | Metadata tokens | Download tokens | Input per book (2 calls) | Output per book |
| --- | --- | --- | --- | --- |
| Typical (6 results, 30 downloads) | 572 | 2,660 | **4,432** | 160 |
| Large (25 results, 42 downloads) | 2,619 | 2,683 | **6,502** | 160 |
| Extreme (40 results, 42 downloads) | 4,191 | 2,683 | **8,074** | 160 |

## Cost per book

Baseline prices: DeepSeek Flash V4.1 1017 **$0.026 / $0.26 per 1M** in/out; Gemini 4
Hydrogen **$1.50 / $7.50 per 1M**. "Retry" adds one extra model call for 30% of books
(low confidence, empty list, or a failed download attempt):

| Scenario | DeepSeek, 2 calls | DeepSeek with 30% retry | Gemini, 2 calls | Gemini with 30% retry |
| --- | --- | --- | --- | --- |
| Typical | $0.000157 | $0.000172 | $0.00785 | $0.00856 |
| Large | $0.000211 | $0.000242 | $0.01095 | $0.01258 |
| Extreme | $0.000252 | $0.000295 | $0.01331 | $0.01565 |

Per 1,000 books (with retry): **DeepSeek ≈ $0.17-0.30**; **Gemini ≈ $8.6-15.7**.
Per 100 books: DeepSeek ≈ $0.02-0.03; Gemini ≈ $0.86-1.57.

Sending the untrimmed payloads instead of the proposed schema costs roughly 2.5× more:
for the large book, raw metadata (~6,944) + raw rows (~7,116) + prompt ≈ 14.9k input
tokens → DeepSeek ≈ $0.00039/book, Gemini ≈ $0.0224/book.

## Variation and error margins

- **Metadata list size** is the main swing: 6 results (typical) vs 25 (large) is 4.6×;
  the 40-result maximum is ~7× typical. De-duplication already trims the worst repeated
  cases (the Hamilton query merged none; other titles merge several).
- **Download list size** barely moves the total: 30 vs 42 rows differs by ~1%, because
  per-row metadata length dominates. A 50-row list with long publishers would reach ~13k
  chars (~3.3k tokens) — still under +25% on the call.
- **Description truncation** is the second lever: dropping it saves ~20-35% of the metadata
  payload (Hamilton 10,477 → 6,804 chars).
- **Tokenizer assumption** adds ±14% (÷4 vs ÷3.5).
- **Provider variance**: Hardcover result counts and AA mirror totals vary day to day;
  two identical queries a day apart can differ by several results.
- **Net accuracy of this estimate**: ±25-35% for a single book; averaged over hundreds of
  books the per-book variation mostly cancels and ±10-15% is realistic.

## Practical conclusions

- Token cost is negligible for either model at this scale: even 10,000 AI-selected books
  would cost roughly **$1.7-3.0 on DeepSeek** or **$86-157 on Gemini**. Model choice
  should be driven by selection quality and latency, not price.
- The fixed prompt is a meaningful fraction of the typical call (~14% typical, ~7% large);
  trimming it matters more than trimming a couple of rows.
- Two calls are worth it: one call spanning both steps would have to carry the full download
  list regardless of the metadata choice (unless the list is fetched eagerly), and mixing
  the two decision contexts makes abstention harder.
- The real cost of the feature is not tokens but the extra searches (metadata + AA) per
  queued book, which already exist in the normal flow — the AI step replaces manual
  clicking, not extra network work.

## Decisions still open

- Preselect top N (e.g. 12) with a cheap string-similarity pass instead of sending every
  result; saves ~30-50% on large lists at the risk of dropping the right candidate.
- Whether to include the 300-char description in the metadata call (accuracy vs ~25%).
- Confidence threshold for auto-download vs abstain-to-error; product decision, not cost.
- One model for both steps or premium only on flagged ambiguity.
- Whether the download step should return md5 or a ranked shortlist for a retry.
- Covers/vision and server-side feature pre-computation are explicitly out of scope here.

## Assumptions recap

- Two model calls per book, one extra call for 30% of books.
- ~600 input / ~80 output tokens of prompt and schema per call.
- 4 chars per token; JSON payload sizes measured on 2026-12-12 from this deployment.
- Prices are per 1M tokens as supplied: DeepSeek $0.026/$0.26, Gemini $1.50/$7.50.
- No images, no descriptions beyond 300 chars, no server-side similarity pre-pass.
