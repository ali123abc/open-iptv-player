"""Movies home page: ranked rows, genre rows, hidden categories and banner artwork."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from conftest import load
from iptv_app.movies_home import MoviesHome
from iptv_app.views.movies_home import HomePane
from iptv_app.vod_browser import HOME, VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.filters import CatalogueFilter
from iptv_core.models import Category, Movie

CATEGORIES = [
    Category(category_id="1", category_name="ENGLISH| Action"),
    Category(category_id="2", category_name="INDIA| Netflix"),
    Category(category_id="3", category_name="Comedy"),
]


def movie(i: int, cat: str, rating: float | None, added: int | None, poster: bool = True) -> Movie:
    return Movie(
        stream_id=i,
        name=f"Demo Film {i}",
        category_id=cat,
        rating=rating,
        added=str(added) if added else None,
        stream_icon="http://img.example.invalid/p.jpg" if poster else None,
    )


MOVIES = {
    "1": [movie(1, "1", 9.0, 100), movie(2, "1", 7.0, 300), movie(3, "1", 0, 200)],
    "2": [movie(4, "2", 9.9, 400)],  # hidden by the language filter
    "3": [movie(5, "3", 8.0, 50), movie(6, "3", 10.0, 500, poster=False), movie(7, "3", 55.0, 10)],
}


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def _home(cat: Catalogue, client: XtreamClient) -> MoviesHome:
    await cat.store("movie", CATEGORIES, MOVIES)
    browser = VodBrowser(cat, client, "movie", CatalogueFilter(enabled=True), home=True)
    await browser.load_categories()
    return MoviesHome(browser)


async def test_ranked_movies_order_and_noise(cat: Catalogue) -> None:
    await cat.store("movie", CATEGORIES, MOVIES)
    added = await cat.ranked_movies("added")
    assert [m.stream_id for m in added] == [4, 2, 3, 1, 5, 7, 6]  # no poster (6) goes last
    rated = await cat.ranked_movies("rating")
    assert [m.stream_id for m in rated][:3] == [4, 1, 5]
    assert 7 not in [m.stream_id for m in rated]  # 55.0 is provider noise
    assert [m.stream_id for m in await cat.ranked_movies("rating", limit=1)] == [4]


async def test_home_sidebar_starts_with_home(cat: Catalogue, client: XtreamClient) -> None:
    home = await _home(cat, client)
    assert home.browser.sidebar()[0].category_id == HOME
    await home.browser.open_category(HOME)
    assert home.browser.items == []


async def test_rows_follow_language_filter(cat: Catalogue, client: XtreamClient) -> None:
    home = await _home(cat, client)
    rows = {r.title: r for r in await home.rows()}
    assert rows["Recently added"].movies[0].stream_id == 2  # 4 is hidden
    assert 4 not in [m.stream_id for r in rows.values() for m in r.movies]
    assert [m.stream_id for m in rows["Top rated"].movies][:2] == [1, 5]
    assert rows["ENGLISH| Action"].category_id == "1"
    assert "INDIA| Netflix" not in rows


async def test_banners_keep_only_films_with_wide_artwork(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    home = await _home(cat, client)
    with_art = load("vod_info")
    sparse = load("vod_info_sparse")
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        vod = request.url.params["vod_id"]
        seen.append(vod)
        return httpx.Response(200, json=with_art if vod == "1" else sparse)

    api.get("/player_api.php", params={"action": "get_vod_info"}).mock(side_effect=answer)
    banners = await home.banners()
    assert [b.movie.stream_id for b in banners] == [1]
    assert banners[0].backdrop.startswith("http")
    assert "4" not in seen  # a hidden film is never looked up
    before = len(seen)
    assert await home.banners() == banners  # remembered until the next sync
    assert len(seen) == before


async def test_banner_lookup_failure_is_ignored(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    home = await _home(cat, client)
    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(500)
    assert await home.banners() == []


async def test_pane_draws_banner_and_rows_off_screen(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    home = await _home(cat, client)
    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(json=load("vod_info"))
    opened: list[int] = []
    played: list[int] = []
    seen: list[str] = []

    async def on_open(m: Movie) -> None:
        opened.append(m.stream_id)

    async def on_play(m: Movie) -> None:
        played.append(m.stream_id)

    async def see_all(category_id: str) -> None:
        seen.append(category_id)

    pane = HomePane(on_open, on_play, see_all)
    pane.set_rows(await home.rows())
    banners = await home.banners()
    pane.set_banners(banners)
    pane.close()
    assert pane.banner_box.visible
    assert len(pane.rows_box.controls) >= 3
    pane.set_banners([])
    assert not pane.banner_box.visible


async def test_view_shows_home_then_search_results(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    from iptv_app.views.vod import VodView

    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(json=load("vod_info"))
    home = await _home(cat, client)

    async def noop(*_: object) -> None:
        return None

    view = VodView(home.browser, on_open=noop, on_category_opened=noop, home=home)
    await view.browser.load_categories()
    await view._show_categories()
    assert view.browser.category_id == HOME
    assert view.home_pane.visible and not view.grid.visible
    await view._home_task  # type: ignore[misc]
    assert view.home_pane.rows_box.controls

    view.search_box.value = "Demo Film 5"  # searches the whole library, not the rows shown
    await view._search_later("Demo Film 5")
    assert view.grid.visible and not view.home_pane.visible
    assert [i.name for i in view.browser.items] == ["Demo Film 5"]

    await view._select("3")  # See all on a genre row: that category's list
    assert view.grid.visible
    assert len(view.grid.controls) == 3
    view.close()


async def test_slow_banner_lookup_keeps_the_others(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from iptv_app import movies_home

    monkeypatch.setattr(movies_home, "BANNER_TIMEOUT", 0.05)
    home = await _home(cat, client)

    async def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["vod_id"] == "1":
            return httpx.Response(200, json=load("vod_info"))
        await asyncio.sleep(1)  # too slow
        return httpx.Response(200, json=load("vod_info"))

    api.get("/player_api.php", params={"action": "get_vod_info"}).mock(side_effect=answer)
    assert [b.movie.stream_id for b in await home.banners()] == [1]
    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(500)
    home._banners = None
    assert await home.banners() == []
    assert home._banners is None  # an empty answer is not remembered


async def test_side_panels_actions_and_saved_films() -> None:
    from iptv_core.downloads import Download

    opened: list[int] = []
    went: list[str] = []
    played: list[str] = []
    to_downloads: list[bool] = []

    async def on_open(m: Movie) -> None:
        opened.append(m.stream_id)

    async def see_all(category_id: str) -> None:
        went.append(category_id)

    async def downloads() -> None:
        to_downloads.append(True)

    async def play_saved(d: Download) -> None:
        played.append(d.title)

    pane = HomePane(on_open, on_open, see_all, downloads, play_saved)
    assert "Nothing saved yet" in str(pane.downloads_box.controls[0].value)  # type: ignore[attr-defined]

    def dl(n: int, kind: str, title: str, status: str, at: float = 0.0) -> Download:
        return Download(
            key=f"{kind}:{n}",
            kind=kind,  # type: ignore[arg-type]
            stream_id=n,
            ext="mp4",
            title=title,
            status=status,  # type: ignore[arg-type]
            added_at=at,
        )

    saved = [
        dl(1, "movie", "Old", "done", 1.0),
        dl(2, "movie", "New", "done", 2.0),
        dl(3, "movie", "Half", "queued"),
        dl(9, "episode", "Ep", "done"),
    ]
    pane.set_downloads(saved)
    tiles = pane.downloads_box.controls
    assert [t.title.value for t in tiles] == ["New", "Old"]  # type: ignore[attr-defined]
    await tiles[0].on_click(None)  # type: ignore[attr-defined]
    assert played == ["New"]

    pane.set_rows([])
    pane.set_actions("7", favourites=True)
    labels = [t.title.value for t in pane.actions_box.controls]  # type: ignore[attr-defined]
    assert labels == ["Browse all categories", "My favourites", "Downloads", "Surprise me"]
    for tile in pane.actions_box.controls:
        await tile.on_click(None)  # type: ignore[attr-defined]
    assert went == ["7", "favourites"] and to_downloads == [True] and opened == []
    pane.set_actions("7", favourites=False)
    assert len(pane.actions_box.controls) == 3


def test_adult_categories_by_marker_and_name() -> None:
    from iptv_core.filters import is_adult_category

    def cat(name: str, flag: object = None) -> Category:
        data: dict[str, object] = {"category_id": "1", "category_name": name}
        if flag is not None:
            data["is_adult"] = flag
        return Category.model_validate(data)

    assert is_adult_category(cat("Anything", "1"))
    assert is_adult_category(cat("Anything", 1))
    assert not is_adult_category(cat("Anything", "0"))
    for name in ("For Adults", "XXX Movies", "18+ Collection", "EN| Adult", "+18"):
        assert is_adult_category(cat(name)), name
    for name in ("Sussex Stories", "Action", "Adulthood", "Family"):
        assert not is_adult_category(cat(name)), name


async def test_adult_films_stay_off_home_but_in_the_library(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    adult = Category(category_id="9", category_name="For Adults")
    cats = [*CATEGORIES, adult]
    movies = {
        **MOVIES,
        "9": [movie(8, "9", 9.5, 900), movie(1, "9", 9.0, 100)],  # 1 is also listed in Action
    }
    await cat.store("movie", cats, movies)
    browser = VodBrowser(cat, client, "movie", CatalogueFilter(enabled=True), home=True)
    await browser.load_categories()
    assert browser.adult_categories == ["9"]
    home = MoviesHome(browser)
    shown = {m.stream_id for r in await home.rows() for m in r.movies}
    assert 8 not in shown and 1 not in shown  # film 1 is in an adult category too
    assert all(r.title != "For Adults" for r in await home.rows())
    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(json=load("vod_info"))
    assert 8 not in [b.movie.stream_id for b in await home.banners()]
    # still reachable: the category list and search
    assert "For Adults" in [c.category_name for c in browser.sidebar()]
    await browser.search("Demo Film 8")
    assert [m.stream_id for m in browser.items] == [8]
    await browser.open_category("9")
    assert {m.stream_id for m in browser.items} == {8, 1}


async def test_catalogue_from_an_older_version_gets_the_adult_column(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE categories (kind TEXT NOT NULL, category_id TEXT NOT NULL,"
        " category_name TEXT NOT NULL, parent_id INTEGER, position INTEGER NOT NULL,"
        " PRIMARY KEY (kind, category_id))"
    )
    db.execute("INSERT INTO categories VALUES ('movie', '1', 'Action', NULL, 0)")
    db.commit()
    db.close()
    c = Catalogue(path)
    try:
        assert [x.is_adult for x in await c.categories("movie")] == [False]
    finally:
        c.close()
