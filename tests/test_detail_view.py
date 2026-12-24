"""Builds the detail screens off-screen: catches widget API mistakes without a display."""

from __future__ import annotations

from typing import cast

import flet as ft
import pytest
import respx

from conftest import load
from iptv_app.detail import MovieDetail, SeriesDetail
from iptv_app.views.detail import MovieDetailView, SeriesDetailView, _poster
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


async def test_play_gets_focus_so_the_remotes_ok_key_works(
    client: XtreamClient, api: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.get("/player_api.php").respond(json=load("vod_info"))
    focused: list[ft.Control] = []

    async def record(self: ft.Control) -> None:
        focused.append(self)

    monkeypatch.setattr(ft.FilledButton, "focus", record)

    async def noop(*_: object) -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=501, name="Demo")), noop, noop)
    await view.start()
    assert focused == [view.play_button]


async def test_movie_view_error_still_playable(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(status_code=401)

    async def noop(*_: object) -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=1, name="Bare")), noop, noop)
    assert view.play_button.disabled
    await view.start()
    assert view.message.visible and "expired" in (view.message.value or "")
    assert not view.play_button.disabled and view.facts.value == ""
    assert not view.facts.visible and not view.plot.visible  # no gaps for what is missing
    assert not view.backdrop.visible and view.backdrop.content is None


async def test_series_view_switches_seasons(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json=load("series_info"))

    async def noop(*_: object) -> None:
        return None

    view = SeriesDetailView(SeriesDetail(client, Series(series_id=701, name="Demo")), noop, noop)
    await view.start()
    assert [o.key for o in view.seasons.options] == ["1", "2"] and view.seasons.value == "1"
    assert len(view.episodes.controls) == 2
    first, second = cast(list[ft.TextButton], view.episodes.controls)
    assert first.autofocus and not second.autofocus  # a remote's OK key starts the first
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


@pytest.mark.parametrize("url", ["http://img.example.invalid/wide.jpg", None])
async def test_backdrop_shows_only_when_the_server_has_one(
    client: XtreamClient, api: respx.MockRouter, url: str | None
) -> None:
    async def noop(*_: object) -> None:
        return None

    movie, series = load("vod_info"), load("series_info")
    movie["info"]["backdrop_path"] = series["info"]["backdrop_path"] = [url] if url else []
    route = api.get("/player_api.php")
    views = (
        (movie, MovieDetailView(MovieDetail(client, Movie(stream_id=1, name="A")), noop, noop)),
        (series, SeriesDetailView(SeriesDetail(client, Series(series_id=1, name="B")), noop, noop)),
    )
    for reply, view in views:
        route.respond(json=reply)
        await view.start()
        assert view.backdrop.visible is bool(url)
        if url:
            artwork = view.backdrop.content
            assert isinstance(artwork, ft.Stack) and isinstance(artwork.controls[0], ft.Image)
            assert artwork.controls[0].src == url
            assert artwork.controls[0].error_content is not None  # a dead link shows nothing


def test_long_titles_use_a_smaller_style(client: XtreamClient) -> None:
    async def noop(*_: object) -> None:
        return None

    def style(name: str) -> object:
        view = MovieDetailView(MovieDetail(client, Movie(stream_id=1, name=name)), noop, noop)
        return view.name.theme_style

    assert style("x" * 28) == ft.TextThemeStyle.DISPLAY_LARGE
    assert style("x" * 29) == ft.TextThemeStyle.HEADLINE_LARGE


def test_missing_or_broken_posters_get_a_placeholder() -> None:
    def icon(holder: object) -> object:
        assert isinstance(holder, ft.Container) and isinstance(holder.content, ft.Icon)
        return holder.content.icon

    missing, dead = _poster(None), _poster("http://img.example.invalid/gone.jpg")
    assert isinstance(missing, ft.Container) and isinstance(dead, ft.Container)
    assert icon(missing.content) == ft.Icons.MOVIE_OUTLINED
    assert isinstance(dead.content, ft.Image)
    assert icon(dead.content.error_content) == ft.Icons.MOVIE_OUTLINED


async def test_series_without_details_has_no_gaps(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php").respond(status_code=401)

    async def noop(*_: object) -> None:
        return None

    view = SeriesDetailView(SeriesDetail(client, Series(series_id=1, name="Bare")), noop, noop)
    # The episodes need the room, so a long plot is cut short.
    assert view.plot.max_lines == 4 and not view.plot.selectable
    await view.start()
    assert view.message.visible
    assert not (view.facts.visible or view.plot.visible or view.backdrop.visible)
    assert not view.seasons.visible
