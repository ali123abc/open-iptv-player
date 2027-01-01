"""Keyboard shortcuts and skip maths for the player."""

from __future__ import annotations

import flet as ft
import flet_video as fv  # type: ignore[import-untyped]
import pytest

from iptv_app.player_keys import (
    _KEYS,
    _ONLY_LIVE,
    Action,
    action_for_key,
    shortcut_help,
    skip_target,
    volume_after,
)
from iptv_app.views.player import PlayerView

URL = "http://xtream.example.invalid/movie/demo_user/demo_pass/1.mkv"


@pytest.mark.parametrize(
    ("key", "action"),
    [
        (" ", Action.PLAY_PAUSE),
        ("F", Action.FULLSCREEN),
        ("f", Action.FULLSCREEN),
        ("Escape", Action.EXIT_FULLSCREEN),
        ("M", Action.MUTE),
        ("Arrow Left", Action.SKIP_BACK),
        ("Arrow Right", Action.SKIP_FORWARD),
        ("Arrow Up", Action.VOLUME_UP),
        ("Arrow Down", Action.VOLUME_DOWN),
        ("X", None),
    ],
)
def test_keys_map_to_actions(key: str, action: Action | None) -> None:
    assert action_for_key(key, live=False) is action


def test_live_tv_cannot_skip_and_modifiers_are_ignored() -> None:
    assert action_for_key("Arrow Left", live=True) is None
    assert action_for_key("Arrow Right", live=True) is None
    assert action_for_key("Arrow Up", live=True) is Action.VOLUME_UP
    assert action_for_key("F", live=False, meta=True) is None  # Cmd+F is not ours
    assert action_for_key("M", live=False, ctrl=True) is None


def test_skip_stays_inside_the_file() -> None:
    assert skip_target(100, 600, 30) == 130
    assert skip_target(5, 600, -10) == 0
    assert skip_target(590, 600, 30) == 600
    assert skip_target(10, 0, 30) == 40  # length not known yet


def test_volume_is_clamped() -> None:
    assert volume_after(95, 10) == 100
    assert volume_after(5, -10) == 0


def _player(monkeypatch: pytest.MonkeyPatch, live: bool = False) -> tuple[PlayerView, list[object]]:
    calls: list[object] = []

    async def position(self: fv.Video) -> ft.Duration:
        return ft.Duration(seconds=100)

    async def duration(self: fv.Video) -> ft.Duration:
        return ft.Duration(seconds=105)

    async def seek(self: fv.Video, to: ft.Duration) -> None:
        calls.append(to.in_milliseconds / 1000)

    async def toggle(self: fv.Video) -> None:
        calls.append("toggle")

    monkeypatch.setattr(fv.Video, "get_current_position", position)
    monkeypatch.setattr(fv.Video, "get_duration", duration)
    monkeypatch.setattr(fv.Video, "seek", seek)
    monkeypatch.setattr(fv.Video, "play_or_pause", toggle)

    async def back() -> None: ...

    return PlayerView("Demo Film", URL, back, live=live), calls


async def test_keys_drive_the_player(monkeypatch: pytest.MonkeyPatch) -> None:
    player, calls = _player(monkeypatch)
    assert await player.handle_key(" ")
    assert await player.handle_key("Arrow Left")
    assert await player.handle_key("Arrow Right")  # 100 + 30 clamps to the 105 s end
    assert calls == ["toggle", 90.0, 105.0]
    assert await player.handle_key("F") and player.video.fullscreen
    assert await player.handle_key("Escape") and not player.video.fullscreen
    assert not await player.handle_key("Q")


async def test_mute_returns_to_the_old_volume(monkeypatch: pytest.MonkeyPatch) -> None:
    player, _ = _player(monkeypatch)
    player.video.volume = 60
    await player.handle_key("M")
    assert player.video.volume == 0
    await player.handle_key("M")
    assert player.video.volume == 60
    await player.handle_key("Arrow Down")
    assert player.video.volume == 50
    await player.handle_key("Arrow Up")
    assert player.video.volume == 60


async def test_live_has_no_skip_buttons_or_skip_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    live, calls = _player(monkeypatch, live=True)
    assert live.skip_buttons == []
    assert not await live.handle_key("Arrow Right") and calls == []


def test_skip_buttons_sit_in_both_sets_of_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    player, _ = _player(monkeypatch)
    for mode, buttons in zip(
        (fv.VideoControlsMode.NORMAL, fv.VideoControlsMode.FULLSCREEN),
        player.skip_buttons,
        strict=True,
    ):
        bar = player.video.controls[mode].bottom_button_bar
        assert all(b in bar for b in buttons)
        assert [b.tooltip for b in buttons] == ["Back 10 seconds", "Forward 30 seconds"]


async def test_skip_button_seeks(monkeypatch: pytest.MonkeyPatch) -> None:
    player, calls = _player(monkeypatch)
    await player.skip_buttons[0][0].on_click(None)  # type: ignore[misc]
    assert calls == [90.0]


async def test_forward_button_seeks_and_a_failing_player_is_survived(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, calls = _player(monkeypatch)
    await player.skip_buttons[0][1].on_click(None)  # type: ignore[misc]  # Flet's handler type
    assert calls == [105.0]  # 100 + 30, kept to the 105 s end

    async def broken(self: fv.Video, to: ft.Duration) -> None:
        raise RuntimeError("player gone")

    monkeypatch.setattr(fv.Video, "seek", broken)
    assert await player.handle_key("Arrow Left")  # logged, not raised


def test_space_alias_and_alt_are_handled() -> None:
    assert action_for_key("Space", live=False) is Action.PLAY_PAUSE
    assert action_for_key("F", live=False, alt=True) is None


def test_help_lists_every_real_key_so_it_cannot_drift() -> None:
    shown = " | ".join(keys for keys, _ in shortcut_help(live=False))
    names = {"ESCAPE": "Esc", "ARROW LEFT": "Left", "ARROW RIGHT": "Right",
             "ARROW UP": "Up", "ARROW DOWN": "Down", "SPACE": "Space", " ": "Space"}  # fmt: skip
    live = " | ".join(keys for keys, _ in shortcut_help(live=True))
    for key, action in _KEYS.items():
        name = {**names, "PAGE UP": "Page Up", "PAGE DOWN": "Page Down"}.get(key, key)
        assert name in (live if action in _ONLY_LIVE else shown)
    assert "Page Up" not in shown  # channel keys mean nothing for a film
    rows = set(_KEYS.values()) - {Action.SKIP_BACK, Action.SKIP_FORWARD}
    assert len(shortcut_help(True)) == len(rows)


def test_live_help_leaves_out_the_skip_keys_and_question_mark_opens_help() -> None:
    what = [w for _, w in shortcut_help(live=True)]
    assert not any("Back" in w or "Forward" in w for w in what)
    assert action_for_key("?", live=True) is Action.HELP
    assert action_for_key("F1", live=False) is Action.HELP
    assert action_for_key("?", False, ctrl=True) is None


async def test_the_help_card_opens_and_any_key_closes_it() -> None:
    async def back() -> None: ...

    view = PlayerView("Demo", URL, back, live=False)
    assert view.help_card.visible is False
    assert await view.handle_key("?") is True and view.help_card.visible is True
    assert await view.handle_key("X") is True and view.help_card.visible is False  # consumed
    assert await view.handle_key("F1") is True and view.help_card.visible is True
    await view.do(Action.HELP)
    assert view.help_card.visible is False
