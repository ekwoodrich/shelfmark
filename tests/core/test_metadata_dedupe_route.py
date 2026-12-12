"""`/api/metadata/search` reports and applies duplicate collapsing.

The route is the one place the whole app reads search results through, so the mode and
the one-off "show all results" override are pinned here: the setting decides, the
request parameter overrides for that one request, and the response says what happened.
"""

from __future__ import annotations

import importlib
from unittest.mock import patch

import pytest

from shelfmark.metadata_providers import BookMetadata, DisplayField, SearchResult


@pytest.fixture(scope="module")
def main_module():
    with patch("shelfmark.download.orchestrator.start"):
        import shelfmark.main as main

        importlib.reload(main)
        return main


def _book(book_id: str, *, rating: str, readers: str, year: int | None = 1925) -> BookMetadata:
    return BookMetadata(
        provider="stub",
        provider_id=book_id,
        title="The Great Gatsby",
        authors=["F. Scott Fitzgerald"],
        publish_year=year,
        cover_url=f"https://example.test/{book_id}.jpg",
        display_fields=[
            DisplayField(label="Rating", value=rating, icon="star"),
            DisplayField(label="Readers", value=readers, icon="users"),
        ],
    )


class _Provider:
    name = "stub"
    display_name = "Stub"
    search_fields: list = []
    account_search_fields: frozenset = frozenset()

    def __init__(self, books: list[BookMetadata]) -> None:
        self.books = books

    def is_available(self) -> bool:
        return True

    def search_paginated(self, options) -> SearchResult:
        del options
        return SearchResult(
            books=list(self.books), page=1, total_found=len(self.books), has_more=False
        )


@pytest.fixture
def provider() -> _Provider:
    return _Provider(
        [_book("1", rating="3.7 (5,795)", readers="10,803"), _book("2", rating="0.0", readers="1")]
    )


@pytest.fixture
def client(main_module, provider):
    with (
        patch("shelfmark.metadata_providers.get_provider", return_value=provider),
        patch("shelfmark.metadata_providers.is_provider_registered", return_value=True),
        patch("shelfmark.metadata_providers.is_provider_enabled", return_value=True),
        patch("shelfmark.metadata_providers.get_provider_kwargs", return_value={}),
        patch.object(main_module, "get_auth_mode", return_value="none"),
    ):
        yield main_module.app.test_client()


def test_duplicates_are_collapsed_and_reported(client) -> None:
    response = client.get("/api/metadata/search?provider=stub&query=gatsby")

    assert response.status_code == 200
    body = response.json
    assert len(body["books"]) == 1
    assert body["books"][0]["provider_id"] == "1", "the record with ratings is kept"
    assert body["dedupe"] == {"mode": "exact", "removed": 1, "before": 2, "after": 1}


def test_show_all_override_returns_the_unmerged_list(client) -> None:
    response = client.get("/api/metadata/search?provider=stub&query=gatsby&dedupe=off")

    assert response.status_code == 200
    body = response.json
    assert [book["provider_id"] for book in body["books"]] == ["1", "2"]
    assert body["dedupe"] == {"mode": "off", "removed": 0, "before": 2, "after": 2}


def test_the_saved_mode_decides_when_no_override_is_sent(client) -> None:
    with patch(
        "shelfmark.core.metadata_routes.app_config.get",
        side_effect=lambda key, default=None, user_id=None: (
            "off" if key == "METADATA_DEDUPE_MODE" else default
        ),
    ):
        response = client.get("/api/metadata/search?provider=stub&query=gatsby")

    assert len(response.json["books"]) == 2
    assert response.json["dedupe"]["mode"] == "off"
