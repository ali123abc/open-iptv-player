from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import flet as ft
import pytest

from iptv_app.global_search import GlobalSearch
from iptv_app.views.search import HINT, SearchView
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.filters import CatalogueFilter
from iptv_core.models import Category, LiveChannel, Movie, Series

NEWS = LiveChannel(stream_id=1, name="Demo News HD", category_id="1")
FILM = Movie(stream_id=2, name="Demo News Story", category_id="10")
HIDDEN = Movie(stream_id=3, name="Demo News Hindi", category_id="11")
SHOW = Series(series_id=4, name="Demo Newsroom", category_id="20")


@pytest.fixture
async def cat(tmp_path: Path) -> Catalogue:
    c = Catalogue(tmp_path / "c.sqlite3")
    await c.store("live", [Category(category_id="1", category_name="News")], {"1": [NEWS]})
    await c.store(
        "movie",
        [
            Category(category_id="10", category_name="ENGLISH| Drama"),
            Category(category_id="11", category_name="INDIA| Hindi"),
        ],
        {"10": [FILM], "11": [HIDDEN]},
    )
    await c.store("series", [Category(category_id="20", category_name="Drama")], {"20": [SHOW]})
    return c


@pytest.fixture
def closing(cat: Catalogue) -> Iterator[Catalogue]:
    yield cat
    cat.close()


async def test_groups_by_kind_and_filters_languages(
    closing: Catalogue, client: XtreamClient
) -> None:
    found = await GlobalSearch(closing, client, CatalogueFilter(enabled=True)).run("demo news")
    assert found.live == [NEWS]
    assert found.movies == [FILM]  # the INDIA| one is hidden, as on the Movies screen
    assert found.series == [SHOW]
    everything = await GlobalSearch(closing, client, CatalogueFilter(enabled=False)).run("news")
    assert {m.stream_id for m in everything.movies} == {2, 3}


async def test_blank_and_unmatched_text(closing: Catalogue, client: XtreamClient) -> None:
    search = GlobalSearch(closing, client, CatalogueFilter(enabled=False))
    assert (await search.run("   ")).empty()
    assert (await search.run("zzz")).empty()


async def test_view_lists_groups_and_opens_results(
    closing: Catalogue, client: XtreamClient
) -> None:
    played: list[str] = []
    opened: list[str] = []

    async def play(channel: LiveChannel) -> None:
        played.append(channel.name)

    async def open_item(item: Movie | Series) -> None:
        opened.append(item.name)

    view = SearchView(GlobalSearch(closing, client, CatalogueFilter(enabled=True)), play, open_item)
    await view.show("demo news")  # not on a page: must not raise
    texts = [c.value for c in view.results.controls if isinstance(c, ft.Text)]
    assert texts == ["Live TV", "Movies", "Series"]
    tiles = [c for c in view.results.controls if isinstance(c, ft.TextButton)]
    assert len(tiles) == 3 and view.message.value == ""
    for tile in tiles:
        assert tile.on_click is not None
        await tile.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
    assert played == ["Demo News HD"]
    assert opened == ["Demo News Story", "Demo Newsroom"]

    await view.show("zzz")
    assert view.results.controls == [] and view.message.value == "Nothing matches."
    await view.show("")
    assert view.message.value == HINT


async def test_says_which_kinds_are_not_downloaded(tmp_path: Path, client: XtreamClient) -> None:
    c = Catalogue(tmp_path / "fresh.sqlite3")
    try:
        await c.store("live", [Category(category_id="1", category_name="News")], {"1": [NEWS]})
        search = GlobalSearch(c, client, CatalogueFilter(enabled=False))
        found = await search.run("news")
        assert found.live == [NEWS] and found.not_downloaded == ["Movies", "Series"]
        view = SearchView(search, _noop, _noop)
        await view.show("zzz")
        assert view.message.value == (
            "Nothing matches. Movies and Series not downloaded yet: open them once to include them."
        )
    finally:
        c.close()


async def test_at_most_thirty_per_kind(tmp_path: Path, client: XtreamClient) -> None:
    c = Catalogue(tmp_path / "many.sqlite3")
    try:
        many = [LiveChannel(stream_id=i, name=f"Demo Channel {i}") for i in range(40)]
        await c.store("live", [Category(category_id="1", category_name="All")], {"1": many})
        found = await GlobalSearch(c, client, CatalogueFilter(enabled=False)).run("demo")
        assert len(found.live) == 30
    finally:
        c.close()


async def _noop(*_: object) -> None:
    return None
