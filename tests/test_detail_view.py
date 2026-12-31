"""Builds the detail screens off-screen: catches widget API mistakes without a display."""

from __future__ import annotations

from pathlib import Path

import flet as ft
import pytest
import respx

from conftest import load
from iptv_app.detail import MovieDetail, SeriesDetail
from iptv_app.views.detail import MovieDetailView, SeriesDetailView, _poster
from iptv_core import XtreamClient
from iptv_core.models import Movie, Series
from iptv_core.progress import ProgressStore, episode_key, movie_key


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


async def test_movie_can_be_marked_watched_and_unwatched(
    client: XtreamClient, api: respx.MockRouter, tmp_path: Path
) -> None:
    api.get("/player_api.php").respond(json=load("vod_info"))

    async def noop(*_: object, **__: object) -> None:
        return None

    store = ProgressStore(tmp_path / "p.sqlite3")
    await store.save(movie_key(501), 600, 6000)  # half way through
    view = MovieDetailView(
        MovieDetail(client, Movie(stream_id=501, name="Demo Film")), noop, noop, store
    )
    await view.start()
    assert view.watched_button.visible and view.watched_button.content == "Mark as watched"
    assert view.start_over_button.visible  # has a resume point
    await view.toggle_watched()
    assert view.watched and view.watched_button.content == "Mark as unwatched"
    assert not view.start_over_button.visible  # the resume point went with it
    assert view.play_button.content == "Play"
    assert await store.get(movie_key(501)) is None  # off Continue watching
    await view.toggle_watched()
    assert not view.watched and view.watched_button.content == "Mark as watched"
    store.close()


async def test_movie_without_progress_store_hides_the_button(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    async def noop(*_: object, **__: object) -> None:
        return None

    view = MovieDetailView(MovieDetail(client, Movie(stream_id=1, name="Bare")), noop, noop)
    assert not view.watched_button.visible
    await view.toggle_watched()  # nothing to do, nothing raised


async def test_episodes_show_a_tick_and_can_be_toggled(
    client: XtreamClient, api: respx.MockRouter, tmp_path: Path
) -> None:
    api.get("/player_api.php").respond(json=load("series_info"))

    async def noop(*_: object, **__: object) -> None:
        return None

    store = ProgressStore(tmp_path / "p.sqlite3")
    view = SeriesDetailView(
        SeriesDetail(client, Series(series_id=701, name="Demo")), noop, noop, store
    )
    await view.start()
    first = view.detail.episodes[0]
    assert view.watched == set()
    await view.toggle_watched(first)
    assert view.watched == {episode_key(first.id)}
    row = view.episodes.controls[0]
    assert isinstance(row, ft.ListTile)
    assert isinstance(row.leading, ft.Icon) and row.leading.icon == ft.Icons.CHECK_CIRCLE
    tooltips = [b.tooltip for b in row.trailing.controls]  # type: ignore[union-attr]
    assert "Mark as unwatched" in tooltips
    other = view.episodes.controls[1]
    assert isinstance(other, ft.ListTile) and other.leading.icon == ft.Icons.PLAY_CIRCLE_OUTLINE  # type: ignore[union-attr]
    await view.toggle_watched(first)
    assert view.watched == set()
    store.close()
