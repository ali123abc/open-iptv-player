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
from iptv_app.playback import LIVE_MPV_OPTIONS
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
    assert view.play_button.content == "Play" and not view.start_over_button.visible
    await view.play()
    assert played[-1][2] == {"key": movie_key(501), "start": 0.0}

    await store.save(movie_key(501), 754, 6000)
    await view.refresh_progress()
    assert view.play_button.content == "Resume from 12:34" and view.start_over_button.visible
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
    tile = cast(ft.ListTile, view.episodes.controls[0])
    assert "Resume from 5:00" in cast(ft.Text, tile.subtitle).value
    assert tile.trailing is not None
    # No resume point: no "Start over", only the watched toggle.
    other = cast(ft.Row, cast(ft.ListTile, view.episodes.controls[1]).trailing)
    assert [b.tooltip for b in other.controls] == ["Mark as watched"]  # type: ignore[attr-defined]
    store.close()


async def _noop(*_: object, **__: object) -> None:
    return None


class _FakeVideo:
    """Behaves like a slow provider: no duration for a while, and early seeks are dropped."""

    def __init__(
        self,
        position: int = 90,
        duration: int = 6000,
        not_ready_polls: int = 0,
        drop_seeks: int = 0,
    ) -> None:
        self.position, self.duration = position, duration
        self.not_ready_polls, self.drop_seeks = not_ready_polls, drop_seeks
        self.seeks: list[Any] = []
        self.stopped = False

    async def get_current_position(self) -> ft.Duration:
        return ft.Duration(seconds=self.position)

    async def get_duration(self) -> ft.Duration:
        if self.not_ready_polls > 0:
            self.not_ready_polls -= 1
            return ft.Duration(seconds=0)
        return ft.Duration(seconds=self.duration)

    async def seek(self, to: ft.Duration) -> None:
        self.seeks.append(to.in_seconds)
        if self.drop_seeks > 0:
            self.drop_seeks -= 1
            return
        self.position = to.in_seconds

    async def stop(self) -> None:
        self.stopped = True


async def test_player_seeks_then_saves_on_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PlayerView, "page", None)
    store = ProgressStore(tmp_path / "p.sqlite3")
    player = PlayerView("Demo Film", URL, _noop, progress=store, key=movie_key(501), start_at=754.0)
    fake = _FakeVideo(position=0)
    player.video = cast(Any, fake)
    await player._on_load(cast(Any, SimpleNamespace()))
    assert player._resumer is not None
    await player._resumer
    assert fake.seeks == [754] and fake.position == 754
    await player.release()
    saved = await store.get(movie_key(501))
    assert saved is not None and saved.position == 754 and saved.duration == 6000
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
    app.switcher = app.mini = None
    monkeypatch.setattr(app, "show", shown.append)
    await app.play("Demo Film", URL, key=movie_key(501), start=754.0)
    player = cast(PlayerView, shown[-1])
    assert player._start_at == 754.0 and player._key == movie_key(501)
    assert player._progress is store
    await app.play("Demo News", URL, live=True)
    assert cast(PlayerView, shown[-1])._progress is None
    store.close()


async def test_resume_waits_for_the_stream_and_retries_a_dropped_seek(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PlayerView, "page", None)
    monkeypatch.setattr("iptv_app.views.player.SEEK_POLL_SECS", 0.001)
    store = ProgressStore(tmp_path / "p.sqlite3")
    await store.save(movie_key(501), 754, 6000)
    player = PlayerView("Film", URL, _noop, progress=store, key=movie_key(501), start_at=754.0)
    fake = _FakeVideo(position=3, not_ready_polls=4, drop_seeks=2)
    player.video = cast(Any, fake)
    await player._on_load(cast(Any, SimpleNamespace()))
    await player.save_position()  # while still on the way: must not overwrite the saved spot
    saved = await store.get(movie_key(501))
    assert saved is not None and saved.position == 754
    assert player._resumer is not None
    await player._resumer
    assert fake.seeks == [754, 754, 754] and fake.position == 754
    await player.release()
    store.close()


async def test_app_gives_films_the_preferred_languages_but_not_live(
    client: XtreamClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from iptv_app.main import App
    from iptv_app.playback import OneStream
    from iptv_core.settings import Settings

    store = ProgressStore(tmp_path / "p.sqlite3")
    shown: list[object] = []
    app = App.__new__(App)
    app.client, app.streams = client, OneStream()
    app.settings = Settings(audio_language="fr", subtitle_language="off")
    app.progress, app._player_guide_task, app.detail_view = store, None, None
    app.switcher = app.mini = None
    monkeypatch.setattr(app, "show", shown.append)
    await app.play("Demo Film", URL, key=movie_key(501))
    film = cast(PlayerView, shown[-1])
    assert film.video.configuration.mpv_properties == {"alang": "fre,fra,fr", "sid": "no"}
    await app.play("Demo News", URL, live=True)
    assert cast(PlayerView, shown[-1]).video.configuration.mpv_properties == LIVE_MPV_OPTIONS
    store.close()
