from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from iptv_app import vod_browser
from iptv_app.live_browser import FAVOURITES, RECENT
from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.favourites import Favourites
from iptv_core.filters import CatalogueFilter
from iptv_core.models import Category, Movie, Series
from iptv_core.recents import Recents

CATEGORIES = [
    Category(category_id="1", category_name="ENGLISH| Action"),
    Category(category_id="2", category_name="INDIA| Netflix"),
    Category(category_id="3", category_name="Mixed"),
]
MOVIES = {
    "1": [Movie(stream_id=1, name="Demo Heist", category_id="1")],
    "2": [Movie(stream_id=2, name="Demo Heist Returns", category_id="2")],
    "3": [
        Movie(stream_id=3, name="Demo Drama (MALAYALAM HD)", category_id="3"),
        Movie(stream_id=4, name="The French Demo", category_id="3"),
    ],
}


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def test_language_filter_hides_categories_and_titles(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    b = VodBrowser(cat, client, "movie")
    await b.load_categories()
    assert [c.category_id for c in b.categories] == ["1", "3"]
    assert b.hidden_categories == 1
    await b.open_category("3")
    assert [m.name for m in b.items] == ["The French Demo"]
    await b.search("heist")
    assert [m.stream_id for m in b.items] == [1]  # the Indian category stays hidden
    await b.search("")
    assert [m.stream_id for m in b.items] == [4]


async def test_search_before_categories_and_without_a_category(
    cat: Catalogue, client: XtreamClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vod_browser, "SEARCH_LIMIT", 1)
    loose = Movie(stream_id=9, name="Demo Heist Loose")  # no category
    await cat.store("movie", CATEGORIES, {**MOVIES, "1": [*MOVIES["1"], loose]})
    b = VodBrowser(cat, client, "movie")
    await b.load_more()  # nothing open yet
    await b.search(" ")
    assert b.items == []
    await b.search("heist")  # categories load on demand; result capped after filtering
    assert len(b.items) == 1 and b.items[0].stream_id in {1, 9}
    monkeypatch.setattr(vod_browser, "SEARCH_LIMIT", 10)
    await b.search("heist")
    assert {m.stream_id for m in b.items} == {1, 9}


async def test_filter_off_shows_everything(cat: Catalogue, client: XtreamClient) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    b = VodBrowser(cat, client, "movie", CatalogueFilter(enabled=False))
    await b.load_categories()
    assert len(b.categories) == 3 and b.hidden_categories == 0
    await b.search("heist")
    assert {m.stream_id for m in b.items} == {1, 2}


async def test_paging_counts_hidden_titles(
    cat: Catalogue, client: XtreamClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vod_browser, "PAGE_SIZE", 3)
    names = [f"Film {i}" if i % 2 else f"Film {i} (HINDI)" for i in range(7)]
    movies = [Movie(stream_id=i, name=n, category_id="1") for i, n in enumerate(names)]
    await cat.store("movie", CATEGORIES[:1], {"1": movies})
    b = VodBrowser(cat, client, "movie")
    await b.open_category("1")
    assert [m.stream_id for m in b.items] == [1] and b.has_more
    await b.load_more()
    await b.load_more()
    assert [m.stream_id for m in b.items] == [1, 3, 5] and not b.has_more


async def test_series_sync_from_server(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php", params={"action": "get_series_categories"}).respond(
        json=[{"category_id": "20", "category_name": "Demo Drama"}]
    )
    api.get("/player_api.php", params={"action": "get_series", "category_id": "20"}).respond(
        json=[{"series_id": "701", "name": "Demo Drama Series", "category_id": "20"}]
    )
    b = VodBrowser(cat, client, "series")
    assert await b.refresh_if_stale() is None
    assert [c.category_id for c in b.categories] == ["20"]
    await b.open_category("20")
    assert isinstance(b.items[0], Series) and b.items[0].series_id == 701
    calls = len(api.calls)
    assert await b.refresh_if_stale() is None and len(api.calls) == calls


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_account_message(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, status: int
) -> None:
    api.get("/player_api.php").respond(status_code=status)
    error = await VodBrowser(cat, client, "movie").refresh_if_stale()
    assert error is not None and "expired" in error


@pytest.mark.parametrize("response", [httpx.Response(500), httpx.Response(200, content=b"<html>")])
async def test_server_errors_keep_saved_list(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, response: httpx.Response
) -> None:
    api.get("/player_api.php").mock(return_value=response)
    error = await VodBrowser(cat, client, "series").refresh_if_stale()
    assert error == "Couldn't update the series list. Showing the saved list."


async def test_failed_sync_keeps_saved_list_and_log_is_clean(
    cat: Catalogue,
    client: XtreamClient,
    api: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    api.get("/player_api.php").mock(
        side_effect=httpx.ConnectError("boom ?username=demo_user&password=demo_pass")
    )
    b = VodBrowser(cat, client, "movie")
    with caplog.at_level(logging.WARNING):
        error = await b.refresh_if_stale(force=True)
    assert error == "Couldn't update the movies list. Showing the saved list."
    assert "demo_pass" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)
    await b.load_categories()
    assert len(b.categories) == 2


async def test_favourites_ignore_the_language_filter(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        b = VodBrowser(cat, client, "movie", CatalogueFilter(enabled=True), favourites=favs)
        await b.load_categories()
        assert b.sidebar()[0].category_id == FAVOURITES
        hidden = MOVIES["2"][0]  # an INDIA| title the filter hides
        assert await b.toggle_favourite(hidden) is True
        assert b.is_favourite(hidden)
        await b.open_category(FAVOURITES)
        assert b.items == [hidden] and b.has_more is False
        await b.search("heist")
        assert b.searching
        assert await b.toggle_favourite(hidden) is False
        assert not b.is_favourite(hidden)
        await b.open_category(FAVOURITES)
        assert b.items == [] and not b.searching
        assert await favs.items("series") == []  # kinds stay apart
    finally:
        favs.close()


async def test_no_store_means_no_favourites(cat: Catalogue, client: XtreamClient) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    b = VodBrowser(cat, client, "movie", CatalogueFilter())
    await b.load_categories()
    assert FAVOURITES not in {c.category_id for c in b.sidebar()}
    assert await b.toggle_favourite(MOVIES["1"][0]) is False


async def test_series_favourites_stay_out_of_movies(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    show = Series(series_id=701, name="Demo Drama", category_id="1")
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        series = VodBrowser(cat, client, "series", CatalogueFilter(), favourites=favs)
        assert await series.toggle_favourite(show) is True
        assert series.is_favourite(show)
        await series.open_category(FAVOURITES)
        assert series.items == [show]
        movies = VodBrowser(cat, client, "movie", CatalogueFilter(), favourites=favs)
        await movies.open_category(FAVOURITES)
        assert movies.items == []
    finally:
        favs.close()


async def test_recently_watched_lists_played_titles(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    recents = Recents(tmp_path / "library.sqlite3")
    b = VodBrowser(cat, client, "movie", recents=recents)
    await b.load_categories()
    assert b.sidebar()[0].category_id == RECENT
    await b.open_category(RECENT)
    assert b.items == []
    await b.record_watched(MOVIES["1"][0])  # open list refreshes at once
    assert [m.stream_id for m in b.items] == [1]
    await b.open_category("1")
    await b.record_watched(MOVIES["3"][0])
    await b.open_category(RECENT)
    assert [m.stream_id for m in b.items] == [3, 1] and not b.has_more
    recents.close()
    await b.record_watched(MOVIES["3"][0])  # a closed store never breaks playing
    assert VodBrowser(cat, client, "movie").sidebar() == []
