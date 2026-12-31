"""Previous and next channel for the live player, free of widgets so it can be tested.

``ChannelRing`` is the list the viewer came from, with a position. ``ChannelSwitcher``
turns quick repeated presses into one switch to the last channel chosen, so a stream is
never opened for a channel the viewer has already moved past (one connection, CLAUDE.md
rule 5).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from iptv_core.models import LiveChannel

log = logging.getLogger(__name__)

SETTLE_SECS = 0.4  # how long after the last press the new channel opens


class ChannelRing:
    """The channels of the list a channel was opened from, wrapping at both ends."""

    def __init__(self, channels: list[LiveChannel], current_id: int) -> None:
        self._channels = list(channels)
        self._index = next(
            (i for i, c in enumerate(self._channels) if c.stream_id == current_id), -1
        )

    @property
    def usable(self) -> bool:
        """False when there is no other channel to move to."""
        return self._index >= 0 and len(self._channels) > 1

    @property
    def current(self) -> LiveChannel | None:
        return self._channels[self._index] if self._index >= 0 else None

    @property
    def position(self) -> tuple[int, int]:
        """1-based place in the list and its length, for a label."""
        return self._index + 1, len(self._channels)

    def step(self, delta: int) -> LiveChannel | None:
        """Move by ``delta`` (wrapping) and return the channel, or None if unusable."""
        if not self.usable:
            return None
        self._index = (self._index + delta) % len(self._channels)
        return self._channels[self._index]

    def sync(self, channel: LiveChannel) -> None:
        """Point at ``channel`` if it is in the list (it opened some other way)."""
        for i, c in enumerate(self._channels):
            if c.stream_id == channel.stream_id:
                self._index = i
                return


class ChannelSwitcher:
    """Collects Previous/Next presses and opens only the channel the viewer ends on."""

    def __init__(
        self,
        ring: ChannelRing,
        play: Callable[[LiveChannel], Awaitable[None]],
        on_pending: Callable[[LiveChannel], None] | None = None,
        settle: float = SETTLE_SECS,
    ) -> None:
        self.ring = ring
        self._play = play
        self._on_pending = on_pending
        self._settle = settle
        self._timer: asyncio.Task[None] | None = None
        self._opening = asyncio.Lock()

    def press(self, delta: int) -> None:
        """One Previous (-1) or Next (+1) press."""
        channel = self.ring.step(delta)
        if channel is None:
            return
        if self._on_pending is not None:
            self._on_pending(channel)  # the title follows each press at once
        if self._timer is not None:
            self._timer.cancel()  # still waiting: the earlier choice is dropped
        self._timer = asyncio.create_task(self._open_after_settle())

    async def _open_after_settle(self) -> None:
        await asyncio.sleep(self._settle)
        self._timer = None  # from here a new press waits its turn instead of cancelling
        async with self._opening:  # one open at a time; each releases the old stream first
            channel = self.ring.current
            if channel is None:
                return
            try:
                await self._play(channel)
            except Exception as exc:  # never takes the app down
                log.warning("Could not switch channel: %s", type(exc).__name__)

    def cancel(self) -> None:
        """Forget a switch that has not started (the viewer left the player)."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
