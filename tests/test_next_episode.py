"""Next episode button, autoplay countdown and the hand-over from the detail screen."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import flet_video as fv  # type: ignore[import-untyped]
import pytest

from iptv_app.detail import SeriesDetail
from iptv_app.playback import NextUp
from iptv_app.views import player as player_module
from iptv_app.views.detail import SeriesDetailView
from iptv_app.views.player import PlayerView
from iptv_core import XtreamClient
from iptv_core.models import Series, SeriesInfo

_ENDED = SimpleNamespace(data=True)  # flet-video sends the stream's bool
_OPENED = SimpleNamespace(data=False)  # ...which is false when a video loads
URL = "http://xtream.example.invalid/series/demo_user/demo_pass/1.mkv"


def _player(started: list[str], live: bool = False, with_next: bool = True) -> PlayerView:
    async def back() -> None: ...

    async def play() -> None:
        started.append("next")

    next_up = NextUp("Demo: 2. Second", play) if with_next else None
    return PlayerView("Demo: 1. Pilot", URL, back, live=live, next_up=next_up)


@pytest.fixture(autouse=True)
def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    async def stop(self: fv.Video) -> None: ...

    monkeypatch.setattr(fv.Video, "stop", stop)
    monkeypatch.setattr(PlayerView, "page", None)  # not on a page
    monkeypatch.setattr(player_module, "AUTOPLAY_SECONDS", 2)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(player_module.asyncio, "sleep", lambda _s: real_sleep(0))


def test_next_button_is_in_both_bars_only_with_a_next_episode() -> None:
    player = _player([])
    for mode, button in zip(
        (fv.VideoControlsMode.NORMAL, fv.VideoControlsMode.FULLSCREEN),
        player.next_buttons,
        strict=True,
    ):
        assert button in player.video.controls[mode].bottom_button_bar
        assert button.tooltip == "Next episode: Demo: 2. Second"
    assert _player([], with_next=False).next_buttons == []  # last episode, films, live


async def test_next_button_plays_the_next_episode() -> None:
    started: list[str] = []
    player = _player(started)
    await cast(Any, player.next_buttons[0].on_click)(None)
    assert started == ["next"]


async def test_autoplay_starts_the_next_episode_after_the_countdown() -> None:
    started: list[str] = []
    player = _player(started)
    player.video.on_complete(_ENDED)
    assert player.autoplay_card.visible
    await player._countdown  # type: ignore[misc]
    assert started == ["next"]
    assert "Demo: 2. Second" in player.autoplay_text.value


async def test_cancel_stops_autoplay() -> None:
    started: list[str] = []
    player = _player(started)
    player.video.on_complete(_ENDED)
    player.cancel_autoplay()
    await asyncio.sleep(0)
    assert started == [] and not player.autoplay_card.visible


async def test_leaving_the_player_cancels_autoplay() -> None:
    started: list[str] = []
    player = _player(started)
    player.video.on_complete(_ENDED)
    task = player._countdown
    await player.release()
    await asyncio.sleep(0)
    assert task is not None and task.cancelled() and started == []


async def test_handing_over_is_not_cancelled_by_releasing_the_old_player() -> None:
    """The app releases this player while the countdown task is opening the next one."""
    player = _player([])
    log: list[str] = []

    async def play() -> None:
        await player.release()  # what the app does before opening the new stream
        await asyncio.sleep(0)
        log.append("opened")

    player.next_up = NextUp("Next", play)
    player.video.on_complete(_ENDED)
    await player._countdown  # type: ignore[misc]
    assert log == ["opened"]


async def test_nothing_happens_when_there_is_no_next_episode() -> None:
    player = _player([], with_next=False)
    player.video.on_complete(_ENDED)
    assert player._countdown is None and not player.autoplay_card.visible


async def test_episode_rows_hand_the_player_the_following_episode(
    client: XtreamClient,
) -> None:
    plays: list[tuple[str, NextUp | None]] = []

    async def on_play(title: str, url: str, next_up: NextUp | None) -> None:
        plays.append((title, next_up))

    async def back() -> None: ...

    detail = SeriesDetail(client, Series(series_id=701, name="Demo"))
    detail.info = SeriesInfo.model_validate(
        {
            "episodes": {
                "1": [{"id": 11, "episode_num": 1, "title": "Pilot"}],
                "2": [{"id": 21, "episode_num": 1, "title": "Back"}],
            }
        }
    )
    view = SeriesDetailView(detail, on_play, back)
    first = detail.info.episodes_in(1)[0]
    await view._play_episode(first)
    title, next_up = plays[-1]
    assert title == "Demo: 1. Pilot" and next_up is not None and next_up.title == "Demo: 1. Back"
    await next_up.play()  # starts season 2's episode, which is the last
    assert plays[-1][0] == "Demo: 1. Back" and plays[-1][1] is None


async def test_a_second_end_event_or_play_now_starts_the_episode_once() -> None:
    started: list[str] = []
    player = _player(started)
    player.video.on_complete(_ENDED)
    first = player._countdown
    player.video.on_complete(_ENDED)  # a repeated event during the countdown
    assert player._countdown is first
    await player.play_next()  # "Play now" cancels the timer
    await asyncio.sleep(0)
    assert started == ["next"] and first is not None and first.cancelled()


async def test_opening_a_video_does_not_show_the_countdown() -> None:
    """Regression: the player reports ``completed=False`` on every load, not only at the end."""
    player = _player([])
    for data in (_OPENED, SimpleNamespace(data="false"), SimpleNamespace(data=None)):
        player.video.on_complete(data)
    assert player._countdown is None and not player.autoplay_card.visible
    player.video.on_complete(SimpleNamespace(data="true"))  # the string form also counts
    assert player._countdown is not None and player.autoplay_card.visible
    player.cancel_autoplay()


async def test_with_autoplay_off_the_end_of_an_episode_does_nothing() -> None:
    started: list[str] = []

    async def back() -> None: ...

    async def play() -> None:
        started.append("next")

    player = PlayerView(
        "Demo: 1. Pilot", URL, back, next_up=NextUp("Demo: 2. Second", play), autoplay_next=False
    )
    player._on_complete(cast(Any, _ENDED))
    await asyncio.sleep(0)
    assert not player.autoplay_card.visible and started == []
