"""Hiding categories the user never watches: browsers, views, saved settings, Settings screen."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import cast

import flet as ft
import pytest

from iptv_app.live_browser import LiveBrowser
from iptv_app.views.live import LiveView
from iptv_app.views.settings import SettingsView
from iptv_app.views.vod import VodView
from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.favourites import Favourites
from iptv_core.models import Category, LiveChannel, Movie
from iptv_core.settings import Settings, load_settings, save_settings

CATS = [
    Category(category_id="1", category_name="News"),
    Category(category_id="2", category_name="Sport"),
]
CHANNELS = {
    "1": [LiveChannel(stream_id=101, name="Demo News", category_id="1")],
    "2": [LiveChannel(stream_id=102, name="Demo Sport", category_id="2")],
}
MOVIE_CATS = [
    Category(category_id="1", category_name="ENGLISH| Action"),
    Category(category_id="2", category_name="ENGLISH| Comedy"),
]
MOVIES = {
    "1": [Movie(stream_id=1, name="Demo Heist", category_id="1")],
    "2": [Movie(stream_id=2, name="Demo Laughs", category_id="2")],
}


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def noop(*_: object) -> None:
    return None


def _ids(browser: LiveBrowser | VodBrowser) -> list[str]:
    return [c.category_id for c in browser.sidebar()]


def _eye(tile: ft.Control) -> ft.IconButton | None:
    trailing = cast(ft.ListTile, tile).trailing
    return trailing if isinstance(trailing, ft.IconButton) else None


async def test_live_hide_removes_from_sidebar_and_records_name(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("live", CATS, CHANNELS)
    saved: dict[str, str] = {}
    b = LiveBrowser(cat, client, hidden=saved)
    await b.load_categories()
    b.hide("2")
    assert _ids(b) == ["1"]
    assert saved == {"2": "Sport"}
    b.hide("nope")  # unknown ids are ignored
    assert saved == {"2": "Sport"}


async def test_vod_hide_keeps_search_finding_titles(cat: Catalogue, client: XtreamClient) -> None:
    await cat.store("movie", MOVIE_CATS, MOVIES)
    b = VodBrowser(cat, client, "movie", hidden={})
    await b.load_categories()
    b.hide("1")
    assert _ids(b) == ["2"]
    await b.search("Heist")
    assert [m.name for m in b.items] == ["Demo Heist"]


async def test_live_view_hide_button_moves_to_next_category(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("live", CATS, CHANNELS)
    changes: list[str] = []

    async def changed() -> None:
        changes.append("saved")

    view = LiveView(
        LiveBrowser(cat, client, hidden={}),
        on_play=noop,
        on_category_opened=noop,
        on_sign_out=noop,
        on_categories_hidden=changed,
    )
    view.update = lambda: None  # type: ignore[method-assign]  # not on a page
    view._started = True
    await view.browser.load_categories()
    await view._show_categories()
    assert view.browser.category_id == "1"
    eye = _eye(view.categories.controls[0])
    assert eye is not None
    await eye.on_click(None)  # type: ignore[arg-type, misc]
    assert changes == ["saved"]
    assert [c.category_id for c in view.browser.sidebar()] == ["2"]
    assert view.browser.category_id == "2"  # the open one was hidden: the next opens
    assert len(view.categories.controls) == 1


async def test_vod_view_tiles_have_hide_button_but_own_entries_do_not(
    cat: Catalogue, client: XtreamClient, tmp_path: Path
) -> None:
    await cat.store("movie", MOVIE_CATS, MOVIES)
    favs = Favourites(tmp_path / "library.sqlite3")
    try:
        view = VodView(
            VodBrowser(cat, client, "movie", favourites=favs, hidden={}),
            on_open=noop,
            on_category_opened=noop,
        )
        view.update = lambda: None  # type: ignore[method-assign]
        await view.browser.load_categories()
        await view._show_categories()
        eyes = [_eye(t) is not None for t in view.categories.controls]
        assert eyes == [False, True, True]  # Favourites has none
    finally:
        favs.close()


def test_hidden_categories_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    s = Settings()
    s.hidden_categories.setdefault("movie", {})["7"] = "Kids"
    save_settings(s, path)
    assert load_settings(path).hidden_categories == {"movie": {"7": "Kids"}}
    assert Settings().hidden_categories == {}


async def test_settings_lists_hidden_and_shows_one_again() -> None:
    hidden = {"live": {"2": "Sport"}, "movie": {"7": "Kids"}}
    shown: list[tuple[str, str]] = []

    async def show(kind: str, category_id: str) -> None:
        shown.append((kind, category_id))
        hidden[kind].pop(category_id)

    view = SettingsView(
        "late_show", True, True, noop, noop, noop, noop, hidden=hidden, on_show_category=show
    )
    view.hidden_list.update = lambda: None  # type: ignore[method-assign]
    texts = [cast(ft.Text, cast(ft.Row, r).controls[0]).value for r in view.hidden_list.controls]
    assert texts == ["Live TV: Sport", "Movies: Kids"]
    button = cast(ft.Row, view.hidden_list.controls[0]).controls[1]
    await cast(ft.TextButton, button).on_click(None)  # type: ignore[arg-type, misc]
    assert shown == [("live", "2")]
    assert len(view.hidden_list.controls) == 1


def test_settings_says_none_hidden_when_empty() -> None:
    view = SettingsView("late_show", True, True, noop, noop, noop, noop)
    only = view.hidden_list.controls[0]
    assert isinstance(only, ft.Text) and only.value.startswith("None")


async def test_movies_hide_click_saves_and_settings_show_restores(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("movie", MOVIE_CATS, MOVIES)
    saved: list[int] = []

    async def changed() -> None:
        saved.append(1)

    hidden: dict[str, str] = {}
    view = VodView(
        VodBrowser(cat, client, "movie", hidden=hidden),
        on_open=noop,
        on_category_opened=noop,
        on_categories_hidden=changed,
    )
    view.update = lambda: None  # type: ignore[method-assign]
    view._started = True
    await view.browser.load_categories()
    await view._show_categories()
    eye = _eye(view.categories.controls[0])
    assert eye is not None
    await eye.on_click(None)  # type: ignore[arg-type, misc]
    assert saved == [1] and view.browser.category_id == "2"

    hidden.pop("1")  # Settings "Show"
    await view.refresh_categories()
    assert len(view.categories.controls) == 2


async def test_hiding_every_category_leaves_an_empty_list(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("live", CATS, CHANNELS)
    view = LiveView(
        LiveBrowser(cat, client, hidden={}),
        on_play=noop,
        on_category_opened=noop,
        on_sign_out=noop,
    )
    view.update = lambda: None  # type: ignore[method-assign]
    view._started = True
    await view.browser.load_categories()
    await view._show_categories()
    for _ in range(2):
        await _eye(view.categories.controls[0]).on_click(None)  # type: ignore[union-attr, arg-type, misc]
    assert view.categories.controls == [] and view.channels.controls == []
