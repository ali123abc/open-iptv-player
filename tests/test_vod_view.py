"""Builds the Movies view off-screen: catches widget API mistakes without a display."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import flet as ft
import pytest

from iptv_app.live_browser import FAVOURITES
from iptv_app.views.vod import VodView, _poster
from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.favourites import Favourites
from iptv_core.filters import CatalogueFilter
from iptv_core.models import Category, Movie


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def _noop(*_: object) -> None:
    return None


async def test_view_renders_saved_list_off_screen(cat: Catalogue, client: XtreamClient) -> None:
    cats = [
        Category(category_id="1", category_name="ENGLISH| Action"),
        Category(category_id="2", category_name="Turkish"),
    ]
    movies = [
        Movie(stream_id=1, name="Demo Heist", category_id="1"),
        Movie(
            stream_id=2,
            name="Demo Poster",
            category_id="1",
            stream_icon="http://img.example.invalid/p.jpg",
        ),
    ]
    await cat.store("movie", cats, {"1": movies})
    browser = VodBrowser(cat, client, "movie", CatalogueFilter(enabled=True))
    view = VodView(browser, on_open=_noop, on_category_opened=_noop)
    await view.browser.load_categories()
    await view._show_categories()  # not on a page: must not raise
    assert len(view.categories.controls) == 1
    assert view.hidden.value.startswith("1 other-language")
    assert len(view.grid.controls) == 2
    opened: list[object] = []

    async def on_open(item: object) -> None:
        opened.append(item)

    view.on_open = on_open  # type: ignore[assignment]
    tile = cast(ft.Container, view.grid.controls[1])
    await tile.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
    assert opened == [view.browser.items[1]]
    bare, with_art = (_poster(m) for m in movies)
    for poster in (bare, with_art):
        assert isinstance(poster, ft.Container) and poster.aspect_ratio == pytest.approx(2 / 3)
    assert isinstance(with_art, ft.Container) and isinstance(with_art.content, ft.Image)
    fallback = with_art.content.error_content  # shown when the artwork doesn't load
    for card, name in ((cast(ft.Container, bare).content, "Demo Heist"), (fallback, "Demo Poster")):
        title = cast(ft.Column, cast(ft.Container, card).content).controls[1]
        assert isinstance(title, ft.Text) and title.value == name


async def test_start_shows_saved_list_then_syncs_once(cat: Catalogue, client: XtreamClient) -> None:
    await cat.store("movie", [Category(category_id="1", category_name="Action")], {"1": []})
    calls: list[bool] = []

    class Browser(VodBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            calls.append(force)
            return "Couldn't update the movies list. Showing the saved list."

    view = VodView(Browser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    await view.start()
    await view.start()  # second visit to the section does nothing
    assert view._sync_task is not None
    await view._sync_task
    assert calls == [False]
    assert view.message.value.startswith("Couldn't update") and not view.progress.visible


async def test_close_cancels_background_sync(cat: Catalogue, client: XtreamClient) -> None:
    class Slow(VodBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            await asyncio.sleep(60)
            return None

    view = VodView(Slow(cat, client, "series"), on_open=_noop, on_category_opened=_noop)
    await view.start()
    view.close()
    assert view._sync_task is not None
    with pytest.raises(asyncio.CancelledError):
        await view._sync_task


async def test_favourites_list_and_hint(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    film = Movie(stream_id=1, name="Demo Heist", category_id="1")
    await cat.store("movie", [Category(category_id="1", category_name="Action")], {"1": [film]})
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        browser = VodBrowser(cat, client, "movie", CatalogueFilter(), favourites=favs)
        view = VodView(browser, on_open=_noop, on_category_opened=_noop, start_category=FAVOURITES)
        await browser.load_categories()
        await view._show_categories()
        assert browser.category_id == FAVOURITES
        assert len(view.categories.controls) == 2
        assert view.message.value.startswith("No favourite movies yet")
        await browser.toggle_favourite(film)  # as the detail page's star does
        await view.favourites_changed()
        assert len(view.grid.controls) == 1 and view.message.value == ""
    finally:
        favs.close()


async def test_recent_series_tile_shows_the_episode(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    from iptv_app.live_browser import RECENT
    from iptv_core.models import Series
    from iptv_core.recents import Recents

    recents = Recents(tmp_path / "r.sqlite3")
    show = Series(series_id=7, name="Demo Show")
    browser = VodBrowser(cat, client, "series", CatalogueFilter(), recents=recents)
    await browser.record_watched(show, "3. Third")
    browser.category_id = RECENT
    browser.items, browser.notes = [show], {7: "3. Third"}
    view = VodView(browser, on_open=_noop, on_category_opened=_noop)
    stack = cast(ft.Stack, view._tile(show))  # Recently watched tiles carry a remove button
    tile = cast(ft.Container, stack.controls[0])
    texts = [c.value for c in cast(ft.Column, tile.content).controls if isinstance(c, ft.Text)]
    assert texts == ["Demo Show", "3. Third"]
    browser.category_id = "1"  # elsewhere in the catalogue the note is not shown
    tile = cast(ft.Container, view._tile(show))
    assert len(cast(ft.Column, tile.content).controls) == 2
    recents.close()


async def test_remove_from_recently_watched(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    from iptv_app.live_browser import RECENT
    from iptv_core.models import Movie
    from iptv_core.recents import Recents

    recents = Recents(tmp_path / "r.sqlite3")
    keep, drop = Movie(stream_id=1, name="Keep"), Movie(stream_id=2, name="Drop")
    browser = VodBrowser(cat, client, "movie", CatalogueFilter(), recents=recents)
    try:
        await browser.record_watched(keep)
        await browser.record_watched(drop)
        await browser.open_category(RECENT)
        view = VodView(browser, on_open=_noop, on_category_opened=_noop)
        view.update = lambda: None  # type: ignore[method-assign]  # not on a page
        stack = cast(ft.Stack, view._tile(drop))
        button = cast(ft.IconButton, cast(ft.Container, stack.controls[1]).content)
        assert button.on_click is not None
        await button.on_click(None)  # type: ignore[arg-type, misc]
        assert [i.name for i in browser.items] == ["Keep"]
        assert [i.name for i in await recents.titles("movie")] == ["Keep"]
        assert isinstance(view._tile(keep), ft.Stack)
        browser.category_id = "1"  # no remove button outside Recently watched
        assert isinstance(view._tile(keep), ft.Container)
    finally:
        recents.close()
