"""Builds the detail screens off-screen: catches widget API mistakes without a display."""

from __future__ import annotations

import flet as ft
import respx

from conftest import load
from iptv_app.detail import MovieDetail, SeriesDetail
from iptv_app.views.detail import MovieDetailView, SeriesDetailView
from iptv_core import XtreamClient
from iptv_core.models import Movie, Series


async def test_movie_view(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json=load("vod_info"))
    played: list[tuple[str, str]] = []

    async def play(title: str, url: str) -> None:
        played.append((title, url))

    async def back() -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=501, name="Demo Film")), play, back)
    await view.start()
    assert view.facts.value == "2024  ·  1 h 42 min  ·  Drama  ·  ★ 7.4"
    assert not view.message.visible and not view.loading.visible
    texts = [c.value for c in view.actions.controls if isinstance(c, ft.Text)]
    assert texts == ["Cast: Demo Actor, Another Actor", "Director: Demo Director"]
    assert not view.play_button.disabled
    await view.play()
    assert played == [
        ("Demo Film", client.movie_url(Movie(stream_id=501, name="x", container_extension="mkv")))
    ]


async def test_movie_view_error_still_playable(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(status_code=401)

    async def noop(*_: object) -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=1, name="Bare")), noop, noop)
    assert view.play_button.disabled
    await view.start()
    assert view.message.visible and "expired" in (view.message.value or "")
    assert not view.play_button.disabled and view.facts.value == ""


async def test_series_view_switches_seasons(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json=load("series_info"))

    async def noop(*_: object) -> None:
        return None

    view = SeriesDetailView(SeriesDetail(client, Series(series_id=701, name="Demo")), noop, noop)
    await view.start()
    assert [o.key for o in view.seasons.options] == ["1", "2"] and view.seasons.value == "1"
    assert len(view.episodes.controls) == 2
    view.choose(2)
    assert len(view.episodes.controls) == 1


async def test_star_toggles_and_redraws(client: XtreamClient) -> None:
    async def noop(*_: object) -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=501, name="Demo Film")), noop, noop)
    assert not view.star.visible  # no favourites store: no star
    state = [False]

    async def star() -> bool:
        state[0] = not state[0]
        return state[0]

    view.set_star(False, star)
    assert view.star.visible and view.star.icon == ft.Icons.STAR_BORDER
    await view.toggle_star()
    assert view.star.icon == ft.Icons.STAR and view.star.tooltip == "Remove from favourites"
    await view.toggle_star()
    assert view.star.icon == ft.Icons.STAR_BORDER
