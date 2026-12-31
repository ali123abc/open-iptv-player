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
