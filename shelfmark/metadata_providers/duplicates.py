"""Collapse metadata search results that describe the same book.

Metadata providers keep more than one record for a single work. Hardcover in particular
carries a canonical record plus contributor-created duplicates, and one of a pair often
has the subtitle folded into its title while the other keeps it in the subtitle field.
They render as identical cards with conflicting rating chips, and choosing either one
leads to the same release list, so the search shows the work once and keeps the richest
record.

Two modes, both narrow on purpose:

- ``exact`` (default): normalized titles including the subtitle are equal, the first
  author matches, and a known year on both records agrees within a year.
- ``with_subtitle``: the above, plus "Title" against "Title: <its own subtitle>" when
  the years agree and the subtitle does not name a distinct product (graphic novel,
  manga, volume, abridged edition, study guide, ...).

The input records are never modified: the representative is rebuilt with
``dataclasses.replace``, so a provider's cached search result is not mutated by a display
decision.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from shelfmark.metadata_providers import BookMetadata, DisplayField

MODE_OFF = "off"
MODE_EXACT = "exact"
MODE_WITH_SUBTITLE = "with_subtitle"
MODES = (MODE_EXACT, MODE_WITH_SUBTITLE, MODE_OFF)
DEFAULT_MODE = MODE_EXACT

_LEADING_ARTICLES = frozenset({"the", "a", "an"})

# Words that make a longer subtitle a different product rather than the same work with a
# fuller title. Deliberately generic: no title-specific handling.
_DISTINCT_SUBTITLE = re.compile(
    r"\b(?:graphic|manga|comic|illustrated|annotated|abridged|abridgement|abridgment|"
    r"dramatized|dramatised|large print|omnibus|box set|boxed set|study guide|summary|"
    r"companion|workbook|volume|vol)\b"
)

_RATING_VALUE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)")


@dataclass(frozen=True)
class DedupeResult:
    """Books after collapsing, plus what the collapse removed."""

    books: list[BookMetadata]
    before: int
    after: int
    groups: int

    @property
    def removed(self) -> int:
        """How many records were folded into another."""
        return self.before - self.after


def normalize_mode(value: object) -> str:
    """Return a known mode, falling back to the default for anything else."""
    mode = str(value or "").strip().lower()
    return mode if mode in MODES else DEFAULT_MODE


def normalize_text(value: str | None) -> str:
    """Fold text for comparison: ASCII, lowercase, no punctuation, no leading article."""
    folded = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    folded = re.sub(r"[^a-z0-9 ]+", " ", folded.lower())
    words = folded.split()
    while words and words[0] in _LEADING_ARTICLES:
        words.pop(0)
    return " ".join(words)


def _full_title(book: BookMetadata) -> str:
    """Title with the subtitle folded in once, so both shapes compare equal."""
    title = book.title or ""
    subtitle = book.subtitle or ""
    if not subtitle:
        return normalize_text(title)
    if normalize_text(subtitle) and normalize_text(subtitle) in normalize_text(title):
        return normalize_text(title)
    return normalize_text(f"{title} {subtitle}")


def _author_key(book: BookMetadata) -> str:
    """Surname plus first initial of the first author, or "" when there is none."""
    if not book.authors:
        return ""
    words = normalize_text(book.authors[0]).split()
    if not words:
        return ""
    return f"{words[-1]} {words[0][0]}"


def _years_agree(left: BookMetadata, right: BookMetadata) -> bool:
    """A missing year never blocks a match; two known years must be within a year."""
    if left.publish_year is None or right.publish_year is None:
        return True
    return abs(int(left.publish_year) - int(right.publish_year)) <= 1


def _folded_by_subtitle(left: BookMetadata, right: BookMetadata) -> bool:
    """Whether one title is the other plus that record's own subtitle."""
    left_title, right_title = _full_title(left), _full_title(right)
    if left_title == right_title:
        return False
    if left_title.startswith(f"{right_title} "):
        longer, longer_title, shorter_title = left, left_title, right_title
    elif right_title.startswith(f"{left_title} "):
        longer, longer_title, shorter_title = right, right_title, left_title
    else:
        return False

    remainder = longer_title[len(shorter_title) + 1 :]
    subtitle = normalize_text(longer.subtitle)
    if not subtitle or remainder != subtitle:
        return False
    if _DISTINCT_SUBTITLE.search(subtitle):
        return False
    return _years_agree(left, right)


def _same_work(left: BookMetadata, right: BookMetadata, mode: str) -> bool:
    left_author, right_author = _author_key(left), _author_key(right)
    if left_author != right_author:
        return False
    # Two anonymous records with the same title and year are as indistinguishable as two
    # attributed ones; an anonymous record is not merged into an attributed one, because
    # nothing confirms they are the same book.

    if mode == MODE_EXACT:
        return _full_title(left) == _full_title(right) and _years_agree(left, right)

    # with_subtitle: an exact match first, then the title/subtitle fold.
    if _full_title(left) == _full_title(right) and _years_agree(left, right):
        return True
    return _folded_by_subtitle(left, right)


def _display_value(fields: Sequence[DisplayField], label: str) -> str:
    for field in fields:
        if field.label.strip().lower() == label:
            return str(field.value)
    return ""


def _rating(book: BookMetadata) -> float:
    match = _RATING_VALUE.match(_display_value(book.display_fields, "rating"))
    if not match:
        return 0.0
    try:
        return float(match.group(1))
    except ValueError:
        return 0.0


def _readers(book: BookMetadata) -> int:
    raw = re.sub(r"[^0-9]", "", _display_value(book.display_fields, "readers"))
    return int(raw) if raw else 0


def _completeness(book: BookMetadata) -> float:
    """How much of a card this record can fill. Used to pick the one to keep."""
    score = 0.0
    score += 3.0 if book.cover_url else 0.0
    score += 2.0 if (book.isbn_13 or book.isbn_10) else 0.0
    score += 2.0 if book.publish_year else 0.0
    score += 2.0 if _rating(book) > 0 else 0.0
    # Popularity separates a canonical record from a stray one with one reader.
    score += min(2.0, math.log10(1 + _readers(book)))
    score += 1.0 if book.publisher else 0.0
    score += 1.0 if book.description else 0.0
    score += 1.0 if book.series_name else 0.0
    score += 0.5 if book.language else 0.0
    score += 0.5 if book.genres else 0.0
    return score


def _with_fill_ins(book: BookMetadata, others: Sequence[BookMetadata]) -> BookMetadata:
    """Copy the kept record, filling in what it lacks from the ones folded into it."""
    changes: dict[str, object] = {}
    single_fields = (
        "cover_url",
        "isbn_10",
        "isbn_13",
        "publish_year",
        "publisher",
        "description",
        "language",
        "series_id",
        "series_name",
        "series_position",
        "series_count",
        "source_url",
        "search_title",
        "search_author",
    )
    for name in single_fields:
        if getattr(book, name, None) in (None, ""):
            for other in others:
                value = getattr(other, name, None)
                if value not in (None, ""):
                    changes[name] = value
                    break

    genres = list(book.genres)
    for other in others:
        for genre in other.genres:
            if genre not in genres:
                genres.append(genre)
    if genres != list(book.genres):
        changes["genres"] = genres

    titles = dict(book.titles_by_language)
    for other in others:
        for code, title in other.titles_by_language.items():
            titles.setdefault(code, title)
    if titles != dict(book.titles_by_language):
        changes["titles_by_language"] = titles

    return replace(book, **changes) if changes else book


def _with_combined_readers(book: BookMetadata, cluster: Sequence[BookMetadata]) -> BookMetadata:
    """Replace the kept record's reader count with the cluster's total.

    Editions of one work each carry their own readers, so keeping only the richest
    record's count makes a merged card look less popular than its parts. The total is the
    one number across editions that still means something; a rating is an average, so it
    stays with the record that was kept.
    """
    total = sum(_readers(member) for member in cluster)
    if total <= 0:
        return book

    fields = list(book.display_fields)
    for index, display_field in enumerate(fields):
        if display_field.label.strip().lower() == "readers":
            fields[index] = replace(display_field, value=f"{total:,}")
            return replace(book, display_fields=fields)

    # The kept record has no readers chip but a folded one does: borrow its shape so the
    # combined count is still shown.
    for member in cluster:
        for display_field in member.display_fields:
            if display_field.label.strip().lower() == "readers":
                fields.append(replace(display_field, value=f"{total:,}"))
                return replace(book, display_fields=fields)
    return book


def merge_duplicate_works(books: Sequence[BookMetadata], mode: str = DEFAULT_MODE) -> DedupeResult:
    """Collapse same-work records, keeping the richest one in provider order."""
    mode = normalize_mode(mode)
    ordered = list(books)
    if mode == MODE_OFF or len(ordered) < 2:
        return DedupeResult(books=ordered, before=len(ordered), after=len(ordered), groups=0)

    parent = list(range(len(ordered)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[max(left_root, right_root)] = min(left_root, right_root)

    for i, book in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            if _same_work(book, ordered[j], mode):
                union(i, j)

    clusters: dict[int, list[int]] = {}
    for index in range(len(ordered)):
        clusters.setdefault(find(index), []).append(index)

    merged: list[BookMetadata] = []
    groups = 0
    for indexes in clusters.values():
        if len(indexes) == 1:
            merged.append(ordered[indexes[0]])
            continue
        groups += 1
        keep = max(indexes, key=lambda i: (_completeness(ordered[i]), -i))
        others = [ordered[i] for i in indexes if i != keep]
        cluster = [ordered[keep], *others]
        merged.append(_with_combined_readers(_with_fill_ins(ordered[keep], others), cluster))

    return DedupeResult(books=merged, before=len(ordered), after=len(merged), groups=groups)
