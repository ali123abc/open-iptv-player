"""A live stream that drops is opened again, a few times, then the error shows."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import flet as ft
import pytest

from iptv_app.playback import LIVE_MPV_OPTIONS, RECONNECT_DELAYS, reconnect_delay
from iptv_app.views.player import PlayerView

URL = "http://xtream.example.invalid/live/demo_user/demo_pass/1.ts"
ENDED = SimpleNamespace(data=True)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ft.Container, "update", lambda self: None)  # not on a page
    monkeypatch.setattr("iptv_app.views.player.reconnect_delay", lambda n: 0.0 if n < 5 else None)


def _player(calls: list[int], live: bool = True, retries: int = 0) -> PlayerView:
    async def back() -> None: ...

    async def drop(attempt: int) -> None:
        calls.append(attempt)

    return PlayerView("News", URL, back, live=live, on_drop=drop, retries=retries)


def test_delays_grow_then_give_up() -> None:
    delays = [reconnect_delay(n) for n in range(len(RECONNECT_DELAYS) + 1)]
    assert delays[:-1] == list(RECONNECT_DELAYS) and delays[-1] is None
    assert reconnect_delay(-1) is None


def test_live_options_reconnect_inside_the_player() -> None:
    assert "reconnect=1" in LIVE_MPV_OPTIONS["stream-lavf-o"]


async def test_end_of_a_live_stream_reopens_it() -> None:
    calls: list[int] = []
    player = _player(calls)
    player.video.on_complete(SimpleNamespace(data=False))  # a video opening is not the end
    await asyncio.sleep(0.01)
    assert calls == []
    player.video.on_complete(ENDED)
    player.video.on_complete(ENDED)  # a second signal must not open a second stream
    await asyncio.sleep(0.01)
    assert calls == [1]
    assert "Reconnecting" in player.error.value


async def test_error_reopens_it_without_showing_credentials() -> None:
    calls: list[int] = []
    player = _player(calls)
    player.video.on_error(SimpleNamespace(data=f"Failed to open {URL}"))
    await asyncio.sleep(0.01)
    assert calls == [1] and "demo_pass" not in player.error.value


async def test_gives_up_after_the_last_retry() -> None:
    calls: list[int] = []
    player = _player(calls, retries=5)
    player.video.on_error(SimpleNamespace(data="Failed to open"))
    await asyncio.sleep(0.01)
    assert calls == [] and player.error_card.visible
    assert "too many times" in player.error.value


async def test_a_released_player_does_not_reconnect() -> None:
    calls: list[int] = []
    player = _player(calls)
    player.video.on_complete(ENDED)
    player.content = None  # released while waiting
    await asyncio.sleep(0.01)
    assert calls == []


async def test_a_movie_that_ends_does_not_reconnect() -> None:
    calls: list[int] = []
    player = _player(calls, live=False)
    player.video.on_complete(ENDED)
    await asyncio.sleep(0.01)
    assert calls == []


async def test_a_frozen_picture_is_treated_as_a_drop(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    player = _player(calls)

    async def position(_: object = None) -> ft.Duration:
        return ft.Duration(seconds=5)  # never moves

    async def playing(_: object = None) -> bool:
        return True

    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(  # only the player's clock; the event loop keeps real time
        "iptv_app.views.player.time", SimpleNamespace(monotonic=lambda: float(next(clock)))
    )

    real_sleep = asyncio.sleep

    async def no_wait(_: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr("iptv_app.views.player.asyncio.sleep", no_wait)
    monkeypatch.setattr(type(player.video), "get_current_position", position)
    monkeypatch.setattr(type(player.video), "is_playing", playing)
    await asyncio.wait_for(player._watch(), 2)
    await real_sleep(0.01)
    assert calls == [1]
