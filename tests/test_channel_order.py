"""Previous and next channel: the order, quick presses, keys and the player's buttons."""

from __future__ import annotations

import asyncio

import flet as ft
import pytest

from iptv_app.channel_order import ChannelRing, ChannelSwitcher
from iptv_app.player_keys import Action, action_for_key
from iptv_app.views.player import PlayerView
from iptv_core.models import LiveChannel

URL = "http://xtream.example.invalid/live/demo_user/demo_pass/1.ts"


def _channels(n: int) -> list[LiveChannel]:
    return [LiveChannel(stream_id=i, name=f"Channel {i}") for i in range(1, n + 1)]


def test_ring_follows_list_order_and_wraps() -> None:
    ring = ChannelRing(_channels(3), current_id=2)
    assert ring.usable and ring.current is not None and ring.current.stream_id == 2
    assert ring.step(1).stream_id == 3  # type: ignore[union-attr]
    assert ring.step(1).stream_id == 1  # type: ignore[union-attr]  # wraps at the end
    assert ring.step(-1).stream_id == 3  # type: ignore[union-attr]  # and at the start


def test_ring_is_unusable_with_one_channel_or_an_unknown_one() -> None:
    assert not ChannelRing(_channels(1), 1).usable
    assert not ChannelRing(_channels(3), 99).usable
    assert ChannelRing(_channels(3), 99).step(1) is None
    assert not ChannelRing([], 1).usable


async def test_quick_presses_open_only_the_last_channel() -> None:
    opened: list[int] = []
    shown: list[int] = []

    async def play(channel: LiveChannel) -> None:
        opened.append(channel.stream_id)

    switcher = ChannelSwitcher(
        ChannelRing(_channels(10), 1), play, lambda c: shown.append(c.stream_id), settle=0.02
    )
    for _ in range(4):
        switcher.press(1)  # 2, 3, 4, 5
    assert shown == [2, 3, 4, 5]  # the title follows every press
    await asyncio.sleep(0.1)
    assert opened == [5]  # one stream, for the channel the viewer ended on


async def test_streams_never_overlap_when_pressed_during_an_open() -> None:
    log: list[str] = []

    async def play(channel: LiveChannel) -> None:
        log.append(f"open {channel.stream_id}")
        await asyncio.sleep(0.05)  # a slow open
        log.append(f"done {channel.stream_id}")

    switcher = ChannelSwitcher(ChannelRing(_channels(5), 1), play, settle=0.01)
    switcher.press(1)
    await asyncio.sleep(0.03)  # the first open has started
    switcher.press(1)
    await asyncio.sleep(0.3)
    assert log == ["open 2", "done 2", "open 3", "done 3"]


async def test_cancel_drops_a_switch_that_has_not_started() -> None:
    opened: list[int] = []

    async def play(channel: LiveChannel) -> None:
        opened.append(channel.stream_id)

    switcher = ChannelSwitcher(ChannelRing(_channels(3), 1), play, settle=0.02)
    switcher.press(1)
    switcher.cancel()
    await asyncio.sleep(0.08)
    assert opened == []


async def test_a_failed_open_does_not_stop_later_switches() -> None:
    opened: list[int] = []

    async def play(channel: LiveChannel) -> None:
        opened.append(channel.stream_id)
        if channel.stream_id == 2:
            raise RuntimeError("boom")

    switcher = ChannelSwitcher(ChannelRing(_channels(5), 1), play, settle=0.01)
    switcher.press(1)
    await asyncio.sleep(0.05)
    switcher.press(1)
    await asyncio.sleep(0.05)
    assert opened == [2, 3]


@pytest.mark.parametrize(
    ("key", "action"),
    [
        ("Page Up", Action.NEXT_CHANNEL),
        ("Page Down", Action.PREVIOUS_CHANNEL),
        ("N", Action.NEXT_CHANNEL),
        ("p", Action.PREVIOUS_CHANNEL),
    ],
)
def test_channel_keys_work_on_live_only(key: str, action: Action) -> None:
    assert action_for_key(key, live=True) is action
    assert action_for_key(key, live=False) is None  # films have no neighbouring channel
    assert action_for_key(key, live=True, meta=True) is None


@pytest.fixture
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ft.Container, "update", lambda self: None)
    monkeypatch.setattr(ft.Text, "update", lambda self: None)


async def _back() -> None: ...


@pytest.mark.usefixtures("_quiet")
async def test_live_player_has_buttons_and_title_and_sends_steps() -> None:
    steps: list[int] = []
    player = PlayerView("News 1", URL, _back, live=True, on_step=steps.append)
    assert len(player.channel_buttons) == 2  # one pair for the window, one for full screen
    assert {b.tooltip.split(" (")[0] for b in player.channel_buttons[0]} == {  # type: ignore[union-attr]
        "Previous channel",
        "Next channel",
    }
    assert [n.value for n in player.names] == ["News 1", "News 1"]
    assert await player.handle_key("Page Up") and await player.handle_key("Page Down")
    for button in player.channel_buttons[0]:
        await button.on_click(None)  # type: ignore[misc]
    assert steps == [1, -1, -1, 1]


@pytest.mark.usefixtures("_quiet")
async def test_pending_switch_updates_the_title_and_stops_a_reconnect() -> None:
    reopened: list[int] = []

    async def drop(attempt: int) -> None:
        reopened.append(attempt)

    player = PlayerView("News 1", URL, _back, live=True, on_drop=drop, on_step=lambda _: None)
    player.show_pending("Sport 2")
    player.show_pending("Film 3")  # a second press must not make "Switching" the line to restore
    player.restore("News 1")
    assert player.guides[0].value == ""
    player.show_pending("Sport 2")
    assert [n.value for n in player.names] == ["Sport 2", "Sport 2"]
    assert player.guides[0].value.startswith("Switching")
    player.restore("News 1")  # the viewer came back to it
    assert [n.value for n in player.names] == ["News 1", "News 1"]
    assert player._dropping is False
    player.show_pending("Sport 2")
    assert player._start_drop("The stream ended.")  # the old stream going away
    await asyncio.sleep(0.01)
    assert reopened == []  # the old channel is not reopened over the new choice


@pytest.mark.usefixtures("_quiet")
async def test_films_and_one_channel_lists_get_no_channel_buttons() -> None:
    film = PlayerView("Film", URL, _back, live=False, on_step=lambda _: None)
    assert film.channel_buttons == []
    single = PlayerView("News 1", URL, _back, live=True)
    assert single.channel_buttons == []


async def test_leaving_cancels_a_switch_waiting_behind_a_slow_open() -> None:
    opened: list[int] = []

    async def play(channel: LiveChannel) -> None:
        opened.append(channel.stream_id)
        await asyncio.sleep(0.08)  # a slow open

    switcher = ChannelSwitcher(ChannelRing(_channels(5), 1), play, settle=0.01)
    switcher.press(1)
    await asyncio.sleep(0.04)  # channel 2 is opening
    switcher.press(1)
    await asyncio.sleep(0.03)  # channel 3 has passed its settle and waits for the lock
    switcher.cancel()  # Back
    await asyncio.sleep(0.2)
    assert opened == [2]  # 3 never opens, so no stream starts on the home screen
    switcher.press(1)  # and a closed switcher takes no more presses
    await asyncio.sleep(0.05)
    assert opened == [2]


async def test_pressing_away_and_back_opens_nothing_and_restores_the_title() -> None:
    opened: list[int] = []
    reverted: list[int] = []

    async def play(channel: LiveChannel) -> None:
        opened.append(channel.stream_id)

    switcher = ChannelSwitcher(
        ChannelRing(_channels(5), 3),
        play,
        on_revert=lambda c: reverted.append(c.stream_id),
        settle=0.02,
    )
    switcher.press(1)
    switcher.press(-1)
    await asyncio.sleep(0.1)
    assert opened == [] and reverted == [3]
