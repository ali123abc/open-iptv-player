"""Builds the Movies view off-screen: catches widget API mistakes without a display."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import flet as ft
import pytest

from iptv_app.views.vod import VodView
from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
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
    view = VodView(VodBrowser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    await view.browser.load_categories()
    await view._show_categories()  # not on a page: must not raise
    assert len(view.categories.controls) == 1
    assert view.hidden.value.startswith("1 other-language")
    assert len(view.grid.controls) == 2
    assert isinstance(view.grid.controls[0], ft.Container)
    view.search_box.value = "zzz"
    await view.browser.search("zzz")
    view._show_items()
    assert view.message.value == "No movies match."
