"""Keyboard shortcuts and skip maths for the player, free of widgets for testing."""

from __future__ import annotations

from enum import Enum

SKIP_BACK = 10.0  # seconds
SKIP_FORWARD = 30.0
VOLUME_STEP = 10.0  # percent


class Action(Enum):
    PLAY_PAUSE = "play_pause"
    FULLSCREEN = "fullscreen"
    EXIT_FULLSCREEN = "exit_fullscreen"
    MUTE = "mute"
    SKIP_BACK = "skip_back"
    SKIP_FORWARD = "skip_forward"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    PREVIOUS_CHANNEL = "previous_channel"
    NEXT_CHANNEL = "next_channel"
    HELP = "help"


_KEYS = {
    " ": Action.PLAY_PAUSE,
    "SPACE": Action.PLAY_PAUSE,
    "F": Action.FULLSCREEN,
    "ESCAPE": Action.EXIT_FULLSCREEN,
    "M": Action.MUTE,
    "ARROW LEFT": Action.SKIP_BACK,
    "ARROW RIGHT": Action.SKIP_FORWARD,
    "ARROW UP": Action.VOLUME_UP,
    "ARROW DOWN": Action.VOLUME_DOWN,
    # Channel up/down, as on a TV remote; N and P for a keyboard without Page keys.
    "PAGE UP": Action.NEXT_CHANNEL,
    "PAGE DOWN": Action.PREVIOUS_CHANNEL,
    "N": Action.NEXT_CHANNEL,
    "P": Action.PREVIOUS_CHANNEL,
    "?": Action.HELP,
    "F1": Action.HELP,
}
# A live channel can't be moved through, and only a live channel has others to flip to.
_NOT_LIVE = {Action.SKIP_BACK, Action.SKIP_FORWARD}
_ONLY_LIVE = {Action.PREVIOUS_CHANNEL, Action.NEXT_CHANNEL}


def action_for_key(
    key: str, live: bool, ctrl: bool = False, alt: bool = False, meta: bool = False
) -> Action | None:
    """The player action for a key press, or None. Shortcuts with modifiers are left alone."""
    if ctrl or alt or meta:
        return None
    action = _KEYS.get(key.upper())
    if action in _NOT_LIVE and live:
        return None
    if action in _ONLY_LIVE and not live:
        return None
    return action


def skip_target(position: float, duration: float, delta: float) -> float:
    """Where to seek, in seconds, kept inside the file."""
    target = position + delta
    if duration > 0:
        target = min(target, duration)
    return max(target, 0.0)


def volume_after(volume: float, delta: float) -> float:
    return min(max(volume + delta, 0.0), 100.0)


_WORDS = {
    Action.PLAY_PAUSE: "Play or pause",
    Action.FULLSCREEN: "Full screen",
    Action.EXIT_FULLSCREEN: "Leave full screen",
    Action.MUTE: "Mute",
    Action.SKIP_BACK: f"Back {SKIP_BACK:.0f} seconds",
    Action.SKIP_FORWARD: f"Forward {SKIP_FORWARD:.0f} seconds",
    Action.VOLUME_UP: "Volume up",
    Action.VOLUME_DOWN: "Volume down",
    Action.PREVIOUS_CHANNEL: "Previous channel",
    Action.NEXT_CHANNEL: "Next channel",
    Action.HELP: "Show or hide this list",
}
_KEY_NAMES = {" ": "Space", "SPACE": "Space", "ESCAPE": "Esc", "ARROW LEFT": "Left",
              "ARROW RIGHT": "Right", "ARROW UP": "Up", "ARROW DOWN": "Down",
              "PAGE UP": "Page Up", "PAGE DOWN": "Page Down"}  # fmt: skip


def shortcut_help(live: bool) -> list[tuple[str, str]]:
    """``(keys, what it does)`` for every shortcut that works here, built from the key table.

    A live channel can't be moved through (no skip keys); channel keys are for live only.
    """
    keys: dict[Action, list[str]] = {}
    for key, action in _KEYS.items():
        name = _KEY_NAMES.get(key, key)
        if (action in _NOT_LIVE and live) or (action in _ONLY_LIVE and not live):
            continue
        if name not in keys.setdefault(action, []):
            keys[action].append(name)
    return [(" or ".join(names), _WORDS[action]) for action, names in keys.items()]
