"""Metadata search results that describe one book are collapsed into one card.

Hardcover keeps a canonical record plus contributor duplicates, and one of a pair often
has the subtitle folded into the title. They render as identical cards with conflicting
rating chips and both lead to the same release list. See
``shelfmark.metadata_providers.duplicates``.
"""

from __future__ import annotations

from shelfmark.metadata_providers import BookMetadata, DisplayField
from shelfmark.metadata_providers.duplicates import (
    MODE_EXACT,
    MODE_OFF,
    MODE_WITH_SUBTITLE,
    merge_duplicate_works,
    normalize_mode,
)


def book(
    *,
    book_id: str,
    title: str,
    subtitle: str | None = None,
    author: str = "Aaron David Miller",
    year: int | None = None,
    cover: str | None = None,
    rating: str | None = None,
    readers: str | None = None,
    publisher: str | None = None,
) -> BookMetadata:
    fields: list[DisplayField] = []
    if rating is not None:
        fields.append(DisplayField(label="Rating", value=rating, icon="star"))
    if readers is not None:
        fields.append(DisplayField(label="Readers", value=readers, icon="users"))
    return BookMetadata(
        provider="hardcover",
        provider_id=book_id,
        title=title,
        subtitle=subtitle,
        authors=[author],
        publish_year=year,
        cover_url=cover,
        publisher=publisher,
        display_fields=fields,
    )


# The shape from the reported search: bare title with no year next to the same title
# carrying its subtitle, a 2008 date and the only rating.
BARE = book(
    book_id="384876", title="The Much Too Promised Land", rating="0.0", readers="2", cover="c1"
)
FULL = book(
    book_id="1630341",
    title="The Much Too Promised Land: America's Elusive Search for Arab-Israeli Peace",
    subtitle="America's Elusive Search for Arab-Israeli Peace",
    year=2008,
    rating="4.0 (1)",
    readers="1",
    cover="c2",
)


def test_with_subtitle_folds_the_bare_title_into_the_subtitled_one():
    result = merge_duplicate_works([BARE, FULL], MODE_WITH_SUBTITLE)

    assert result.before == 2
    assert result.after == 1
    assert result.groups == 1
    kept = result.books[0]
    assert kept.provider_id == "1630341", "the record with the year and rating is kept"
    assert kept.publish_year == 2008
    assert kept.display_fields[0].value == "4.0 (1)"
    assert kept.display_fields[1].value == "3", "readers from both records are combined (2 + 1)"


def test_readers_are_summed_across_the_merged_records():
    left = book(book_id="1", title="Dune", author="Frank Herbert", year=1965, readers="1,200")
    right = book(book_id="2", title="Dune", author="Frank Herbert", year=1965, readers="34")
    third = book(book_id="3", title="Dune", author="Frank Herbert", year=1965, readers="1")

    result = merge_duplicate_works([left, right, third], MODE_EXACT)

    kept = result.books[0]
    readers = next(f for f in kept.display_fields if f.label == "Readers")
    assert readers.value == "1,235"


def test_a_kept_record_without_a_readers_chip_borrows_the_combined_count():
    plain = book(book_id="1", title="Dune", author="Frank Herbert", year=1965)
    with_readers = book(book_id="2", title="Dune", author="Frank Herbert", year=1965, readers="7")

    result = merge_duplicate_works([plain, with_readers], MODE_EXACT)

    readers = [f.value for f in result.books[0].display_fields if f.label == "Readers"]
    assert readers == ["7"]


def test_no_readers_anywhere_adds_no_chip():
    left = book(book_id="1", title="Dune", author="Frank Herbert", year=1965)
    right = book(book_id="2", title="Dune", author="Frank Herbert", year=1965)

    result = merge_duplicate_works([left, right], MODE_EXACT)

    assert result.books[0].display_fields == []


def test_exact_mode_leaves_the_subtitle_pair_alone():
    result = merge_duplicate_works([BARE, FULL], MODE_EXACT)

    assert [b.provider_id for b in result.books] == ["384876", "1630341"]
    assert result.removed == 0


def test_exact_mode_merges_identical_titles_and_keeps_the_richest_record():
    canonical = book(
        book_id="1",
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        year=1925,
        cover="good",
        rating="3.7 (5,795)",
        readers="10,803",
    )
    stray = book(
        book_id="2",
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        year=1925,
        rating="0.0",
        readers="1",
    )
    other_stray = book(
        book_id="3",
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        year=1925,
        rating="4.0 (1)",
        readers="1",
        publisher="Scribner",
    )

    result = merge_duplicate_works([stray, other_stray, canonical], MODE_EXACT)

    assert result.after == 1
    assert result.removed == 2
    kept = result.books[0]
    assert kept.provider_id == "1"
    assert kept.display_fields[1].value == "10,805", "10,803 + 1 + 1 combined"
    assert kept.publisher == "Scribner", "missing fields are filled from folded records"


def test_subtitle_that_names_a_different_product_is_not_folded():
    base = book(book_id="1", title="Sapiens", author="Yuval Noah Harari", year=None)
    graphic = book(
        book_id="2",
        title="Sapiens: A Graphic History, Volume 2",
        subtitle="A Graphic History, Volume 2",
        author="Yuval Noah Harari",
        year=None,
    )

    result = merge_duplicate_works([base, graphic], MODE_WITH_SUBTITLE)

    assert result.after == 2, "a graphic adaptation is its own work"


def test_distant_years_block_the_subtitle_fold():
    base = book(book_id="1", title="Sapiens", author="Yuval Noah Harari", year=2011)
    graphic = book(
        book_id="2",
        title="Sapiens: A Brief History of Humankind",
        subtitle="A Brief History of Humankind",
        author="Yuval Noah Harari",
        year=2019,
    )

    result = merge_duplicate_works([base, graphic], MODE_WITH_SUBTITLE)

    assert result.after == 2


def test_different_authors_never_merge():
    left = book(book_id="1", title="Dune", author="Frank Herbert", year=1965)
    right = book(book_id="2", title="Dune", author="Brian Herbert", year=1965)

    assert merge_duplicate_works([left, right], MODE_EXACT).after == 2


def test_a_named_author_never_merges_into_an_anonymous_record():
    named = book(book_id="1", title="Dune", author="Frank Herbert", year=1965)
    anonymous = book(book_id="2", title="Dune", author="", year=1965)

    assert merge_duplicate_works([named, anonymous], MODE_WITH_SUBTITLE).after == 2


def test_records_without_an_author_merge_only_with_each_other():
    anonymous = book(book_id="1", title="Sapiens", author="", year=None)
    also_anonymous = book(book_id="2", title="Sapiens", author="", year=None)
    attributed = book(book_id="3", title="Sapiens", author="Yuval Noah Harari", year=None)

    result = merge_duplicate_works([anonymous, also_anonymous, attributed], MODE_WITH_SUBTITLE)

    assert len(result.books) == 2, "the two anonymous records fold, the attributed one stays"
    assert {b.provider_id for b in result.books} == {"1", "3"}


def test_off_mode_and_unknown_values_keep_everything():
    assert merge_duplicate_works([BARE, FULL], MODE_OFF).books == [BARE, FULL]
    assert merge_duplicate_works([BARE, FULL], "nonsense").after == 2
    assert normalize_mode("nonsense") == MODE_EXACT


def test_input_records_are_not_mutated():
    result = merge_duplicate_works([BARE, FULL], MODE_WITH_SUBTITLE)

    assert BARE.publisher is None
    assert FULL.publisher is None
    assert result.books[0].publish_year == 2008, "kept record keeps its own fields"


def test_provider_order_is_preserved():
    first = book(book_id="1", title="Dune", author="Frank Herbert", year=1965)
    second = book(book_id="2", title="Something Else", author="Someone", year=2000)
    dup = book(book_id="3", title="Dune", author="Frank Herbert", year=1965, readers="9")

    result = merge_duplicate_works([first, second, dup], MODE_EXACT)

    assert [b.title for b in result.books] == ["Dune", "Something Else"]
    assert result.books[0].provider_id == "3", (
        "the cluster keeps its first position, richest record"
    )
