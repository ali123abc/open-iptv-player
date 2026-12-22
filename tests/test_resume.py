"""Resume where you left off: detail screens offer it and the player saves and seeks."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import flet as ft
import pytest
import respx

from conftest import load
from iptv_app.detail import MovieDetail, SeriesDetail, format_clock
from iptv_app.views.detail import MovieDetailView, SeriesDetailView
from iptv_app.views.player import PlayerView
from iptv_core import XtreamClient
from iptv_core.models import Movie, Series
from iptv_core.progress import ProgressStore, episode_key, movie_key

URL = "http://xtream.example.invalid/movie/demo_user/demo_pass/501.mkv"


def test_clock_labels() -> None:
    assert format_clock(754) == "12:34"
    assert format_clock(3723) == "1:02:03"
    assert format_clock(-5) == "0:00"


async def test_movie_offers_resume_and_start_over(
    client: XtreamClient, api: respx.MockRouter, tmp_path: Path
) -> None:
    api.get("/player_api.php").respond(json=load("vod_info"))
    store = ProgressStore(tmp_path / "p.sqlite3")
    played: list[tuple[str, str, dict[str, Any]]] = []

    async def play(title: str, url: str, **kw: Any) -> None:
        played.append((title, url, kw))

    async def back() -> None:
        return None

    view = MovieDetailView(
        MovieDetail(client, Movie(stream_id=501, name="Demo Film")), play, back, store
    )
    await view.start()
    assert view.play_button.text == "Play" and not view.start_over_button.visible
    await view.play()
    assert played[-1][2] == {"key": movie_key(501), "start": 0.0}

    await store.save(movie_key(501), 754, 6000)
    await view.refresh_progress()
    assert view.play_button.text == "Resume from 12:34" and view.start_over_button.visible
    await view.play()
    assert played[-1][2]["start"] == 754
    await view.play(from_start=True)
    assert played[-1][2]["start"] == 0.0
    store.close()


async def test_episode_resumes_where_it_stopped(
    client: XtreamClient, api: respx.MockRouter, tmp_path: Path
) -> None:
    api.get("/player_api.php").respond(json=load("series_info"))
    store = ProgressStore(tmp_path / "p.sqlite3")
    view = SeriesDetailView(
        SeriesDetail(client, Series(series_id=701, name="Demo")), _noop, _noop, store
    )
    await view.start()
    first = view.detail.episodes[0]
    await store.save(episode_key(first.id), 300, 2700)
    await view.refresh_progress()
    view._show_episodes()
    tile = cast(ft.ListTile, view.episodes.controls[0])
    assert "Resume from 5:00" in cast(ft.Text, tile.subtitle).value
    assert tile.trailing is not None
    assert cast(ft.ListTile, view.episodes.controls[1]).trailing is None
    store.close()


async def _noop(*_: object, **__: object) -> None:
    return None


class _FakeVideo:
    def __init__(self, position: int = 90, duration: int = 6000) -> None:
        self.position, self.duration = position, duration
        self.seeks: list[Any] = []
        self.stopped = False

    async def get_current_position(self) -> ft.Duration:
        return ft.Duration(seconds=self.position)

    async def get_duration(self) -> ft.Duration:
        return ft.Duration(seconds=self.duration)

    async def seek(self, to: ft.Duration) -> None:
        self.seeks.append(to.in_seconds)

    async def stop(self) -> None:
        self.stopped = True


async def test_player_seeks_then_saves_on_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PlayerView, "page", None)
    store = ProgressStore(tmp_path / "p.sqlite3")
    player = PlayerView("Demo Film", URL, _noop, progress=store, key=movie_key(501), start_at=754.0)
    fake = _FakeVideo(position=800)
    player.video = cast(Any, fake)
    await player._on_load(cast(Any, SimpleNamespace()))
    assert fake.seeks == [754]
    await player.release()
    saved = await store.get(movie_key(501))
    assert saved is not None and saved.position == 800 and saved.duration == 6000
    assert fake.stopped
    store.close()


async def test_live_and_unkeyed_players_save_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PlayerView, "page", None)
    store = ProgressStore(tmp_path / "p.sqlite3")
    live = PlayerView("News", URL, _noop, live=True, progress=store, key="movie:1")
    plain = PlayerView("Film", URL, _noop, progress=store)
    for player in (live, plain):
        player.video = cast(Any, _FakeVideo(position=500))
        await player._on_load(cast(Any, SimpleNamespace()))
        await player.release()
    assert await store.recent() == []
    store.close()


async def test_a_failing_player_never_breaks_saving(tmp_path: Path) -> None:
    store = ProgressStore(tmp_path / "p.sqlite3")
    player = PlayerView("Film", URL, _noop, progress=store, key=movie_key(1))

    class Broken(_FakeVideo):
        async def get_current_position(self) -> ft.Duration:
            raise RuntimeError("player gone")

    player.video = cast(Any, Broken())
    await player.save_position()
    await asyncio.sleep(0)
    assert await store.recent() == []
    store.close()


async def test_app_passes_the_resume_point_to_the_player(
    client: XtreamClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the real ``App.play``: a local helper once shadowed ``start`` there."""
    from iptv_app.main import App
    from iptv_app.playback import OneStream
    from iptv_core.settings import Settings

    store = ProgressStore(tmp_path / "p.sqlite3")
    shown: list[object] = []
    app = App.__new__(App)  # the real one needs a page
    app.client, app.settings, app.streams = client, Settings(), OneStream()
    app.progress, app._player_guide_task, app.detail_view = store, None, None
    monkeypatch.setattr(app, "show", shown.append)
    await app.play("Demo Film", URL, key=movie_key(501), start=754.0)
    player = cast(PlayerView, shown[-1])
    assert player._start_at == 754.0 and player._key == movie_key(501)
    assert player._progress is store
    await app.play("Demo News", URL, live=True)
    assert cast(PlayerView, shown[-1])._progress is None
    store.close()
