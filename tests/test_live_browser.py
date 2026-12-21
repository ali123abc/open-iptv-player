from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import flet as ft
import httpx
import pytest
import respx

from conftest import load
from iptv_app import live_browser
from iptv_app.live_browser import LiveBrowser
from iptv_app.views import live as views_live
from iptv_app.views.live import LiveView
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.favourites import Favourites
from iptv_core.models import Category, LiveChannel


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


def mock_live(api: respx.MockRouter) -> None:
    live = load("live_streams")
    api.get("/player_api.php", params={"action": "get_live_categories"}).respond(
        json=load("live_categories")
    )
    for i, ch in enumerate(live, start=1):
        api.get(
            "/player_api.php", params={"action": "get_live_streams", "category_id": str(i)}
        ).respond(json=[ch])


async def test_first_open_syncs_and_browses(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    assert await b.refresh_if_stale() is None
    assert [c.category_id for c in b.categories] == ["1", "2"]
    await b.open_category("2")
    assert [c.name for c in b.channels] == ["Demo Sport 4K"]
    await b.search("news")
    assert [c.name for c in b.channels] == ["Demo News HD"]
    await b.search("  ")
    assert [c.name for c in b.channels] == ["Demo Sport 4K"]


async def test_fresh_cache_is_not_refetched(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    await b.refresh_if_stale()
    calls = len(api.calls)
    await b.refresh_if_stale()
    assert len(api.calls) == calls


async def test_failed_sync_keeps_saved_channels(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    await b.refresh_if_stale()
    api.clear()
    api.get("/player_api.php").mock(side_effect=httpx.ConnectError("down"))
    error = await b.refresh_if_stale(force=True)
    assert error is not None and "saved list" in error
    await b.load_categories()
    assert len(b.categories) == 2


async def test_paging(cat: Catalogue, client: XtreamClient, monkeypatch) -> None:
    monkeypatch.setattr(live_browser, "PAGE_SIZE", 4)
    chans = [LiveChannel(stream_id=i, name=f"Channel {i}") for i in range(10)]
    await cat.store("live", [Category(category_id="1", category_name="All")], {"1": chans})
    b = LiveBrowser(cat, client)
    await b.open_category("1")
    assert len(b.channels) == 4 and b.has_more
    await b.load_more()
    await b.load_more()
    assert [c.stream_id for c in b.channels] == list(range(10)) and not b.has_more


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_account_gets_its_own_message(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, status: int
) -> None:
    api.get("/player_api.php").respond(status_code=status)
    error = await LiveBrowser(cat, client).refresh_if_stale()
    assert error is not None and "expired" in error


async def test_sync_failure_log_has_no_credentials(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    api.get("/player_api.php").mock(
        side_effect=httpx.ConnectError("boom ?username=demo_user&password=demo_pass")
    )
    with caplog.at_level(logging.WARNING):
        await LiveBrowser(cat, client).refresh_if_stale()
    assert caplog.records and "demo_pass" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)


async def test_favourites_category_lists_starred_channels(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    news = LiveChannel(stream_id=101, name="Demo News HD", category_id="1")
    sport = LiveChannel(stream_id=102, name="Demo Sport 4K", category_id="2")
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [news]})
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        b = LiveBrowser(cat, client, favourites=favs)
        await b.load_categories()
        assert [c.category_id for c in b.sidebar()] == [live_browser.FAVOURITES, "1"]
        assert [c.category_id for c in b.categories] == ["1"]  # real ones only

        assert await b.toggle_favourite(news) is True
        assert await b.toggle_favourite(sport) is True
        assert b.favourite_ids == {101, 102}
        await b.open_category(live_browser.FAVOURITES)
        assert [c.name for c in b.channels] == ["Demo Sport 4K", "Demo News HD"]
        assert b.has_more is False

        assert await b.toggle_favourite(sport) is False
        assert [c.name for c in b.channels] == ["Demo News HD"]  # gone from the open list
        assert b.favourite_ids == {101}

        again = LiveBrowser(cat, client, favourites=favs)
        await again.load_categories()
        assert again.favourite_ids == {101}  # stars come back from the library file
    finally:
        favs.close()


async def test_no_favourites_store_means_no_favourites_entry(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": []})
    b = LiveBrowser(cat, client)
    await b.load_categories()
    assert [c.category_id for c in b.sidebar()] == ["1"]
    assert await b.toggle_favourite(LiveChannel(stream_id=1, name="Demo")) is False


async def test_view_stars_and_empty_favourites_hint(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    news = LiveChannel(stream_id=101, name="Demo News HD", category_id="1")
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [news]})
    favs = Favourites(tmp_path / "library.sqlite3")

    async def noop(*_: object) -> None:
        return None

    try:
        view = LiveView(
            LiveBrowser(cat, client, favourites=favs),
            on_play=noop,
            on_category_opened=noop,
            on_sign_out=noop,
        )
        view.update = lambda: None  # type: ignore[method-assign]  # not on a page
        await view.browser.load_categories()
        await view._show_categories()
        assert len(view.categories.controls) == 2
        row = view.channels.controls[0]
        assert isinstance(row, ft.ListTile) and isinstance(row.trailing, ft.IconButton)
        assert row.trailing.icon == ft.Icons.STAR_BORDER

        await view._open(live_browser.FAVOURITES)
        assert view.message.value == views_live.NO_FAVOURITES
        await view.browser.toggle_favourite(news)
        await view._open(live_browser.FAVOURITES)
        assert view.message.value == ""
        row = view.channels.controls[0]
        assert isinstance(row, ft.ListTile) and isinstance(row.trailing, ft.IconButton)
        assert row.trailing.icon == ft.Icons.STAR
    finally:
        favs.close()


async def test_unstarring_a_search_hit_keeps_it_listed(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    news = LiveChannel(stream_id=101, name="Demo News HD", category_id="1")
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [news]})
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        b = LiveBrowser(cat, client, favourites=favs)
        await b.toggle_favourite(news)
        await b.open_category(live_browser.FAVOURITES)
        await b.search("news")
        assert await b.toggle_favourite(b.channels[0]) is False
        assert [c.name for c in b.channels] == ["Demo News HD"]
        assert b.favourite_ids == set()
    finally:
        favs.close()


async def test_star_button_and_saved_start_category(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    news = LiveChannel(stream_id=101, name="Demo News HD", category_id="1")
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [news]})
    favs = Favourites(tmp_path / "library.sqlite3")

    async def noop(*_: object) -> None:
        return None

    try:
        await favs.add(news)
        view = LiveView(
            LiveBrowser(cat, client, favourites=favs),
            on_play=noop,
            on_category_opened=noop,
            on_sign_out=noop,
            start_category=live_browser.FAVOURITES,
        )
        view.update = lambda: None  # type: ignore[method-assign]  # not on a page
        await view.browser.load_categories()
        await view._show_categories()
        assert view.browser.category_id == live_browser.FAVOURITES
        row = view.channels.controls[0]
        assert isinstance(row, ft.ListTile) and isinstance(row.trailing, ft.IconButton)
        assert row.trailing.on_click is not None
        await row.trailing.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
        assert view.channels.controls == []
        assert view.message.value == views_live.NO_FAVOURITES
        await view._open("1")
        assert view.message.value == ""
    finally:
        favs.close()
