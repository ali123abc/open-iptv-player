"""How the app treats downloads around playback (one connection per line)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from iptv_app.main import App
from iptv_app.playback import OneStream
from iptv_core.settings import Settings


class FakeManager:
    def __init__(self, offline: Path | None) -> None:
        self.offline, self.events = offline, []  # type: ignore[var-annotated]

    async def pause(self) -> None:
        self.events.append("pause")

    async def resume(self) -> None:
        self.events.append("resume")

    async def offline_path(self, kind: str, stream_id: int) -> Path | None:
        self.events.append((kind, stream_id))
        return self.offline


class FakePlayer:
    def __init__(self, title: str, url: str, **kw: Any) -> None:
        self.url = url

    async def release(self) -> None: ...


def make_app(manager: FakeManager, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("iptv_app.main.PlayerView", FakePlayer)
    app = App.__new__(App)
    app.show = lambda view: None
    app.settings = Settings()
    app.progress = None
    app.downloads = manager
    app.streams = OneStream()
    app.detail_view = app.home = None
    app._player_guide_task = None
    app.live_view = app.switcher = app.guide_view = app.mini = None
    return app


async def test_offline_file_is_found_from_the_progress_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tmp_path / "movie-5.mp4"
    app = make_app(FakeManager(f), monkeypatch)
    assert await app._offline_file("movie:5") == str(f)
    assert await app._offline_file("episode:9") == str(f)
    assert await app._offline_file(None) is None
    assert await app._offline_file("live:3") is None  # live is never downloaded
    assert await app._offline_file("movie:abc") is None


async def test_playing_online_pauses_downloads_and_returning_resumes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = FakeManager(None)
    app = make_app(manager, monkeypatch)
    await app.play("Film", "https://xtream.example.invalid/movie/demo_user/demo_pass/5.mp4")
    assert manager.events[-1] == "pause"
    await app.back_from_player()
    assert manager.events[-1] == "resume"


async def test_playing_a_saved_file_does_not_pause_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = FakeManager(tmp_path / "movie-5.mp4")
    app = make_app(manager, monkeypatch)
    await app.play("Film", "", key="movie:5")
    assert "pause" not in manager.events
    assert app.streams.current.url == str(tmp_path / "movie-5.mp4")


async def test_missing_file_is_reported_not_played(monkeypatch: pytest.MonkeyPatch) -> None:
    from iptv_core.downloads import Download

    app = make_app(FakeManager(None), monkeypatch)
    shown: list[object] = []
    app.page = type("P", (), {"show_dialog": lambda self, d: shown.append(d)})()
    await app._play_download(Download("movie:5", "movie", 5, "mp4", "Film", "done"))
    assert len(shown) == 1 and app.streams.current is None
