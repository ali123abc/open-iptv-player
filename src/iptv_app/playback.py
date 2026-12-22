"""One-stream rule and error wording for playback, kept free of widgets for testing.

Many Xtream lines allow a single connection, so the previous stream must be fully
stopped and released before the next one is requested (CLAUDE.md rule 5).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from iptv_core.redact import redact

log = logging.getLogger(__name__)


class Stream(Protocol):
    async def release(self) -> None:
        """Stop playback and close the connection to the server."""


@dataclass(frozen=True)
class NextUp:
    """The episode that follows the one playing, and how to start it."""

    title: str
    play: Callable[[], Awaitable[None]]


class OneStream:
    """Holds at most one open stream; opening a new one releases the old one first."""

    def __init__(self) -> None:
        self._current: Stream | None = None
        self._lock = asyncio.Lock()

    @property
    def current(self) -> Stream | None:
        return self._current

    async def open(self, start: Callable[[], Awaitable[Stream]]) -> Stream:
        async with self._lock:
            await self._release()
            self._current = await start()
            return self._current

    async def close(self) -> None:
        async with self._lock:
            await self._release()

    async def _release(self) -> None:
        old, self._current = self._current, None
        if old is None:
            return
        try:
            await old.release()
        except Exception as exc:  # a broken player must not block the next stream
            # No traceback: player errors can carry the stream URL, which holds credentials.
            log.warning("Releasing the previous stream failed: %s", redact(str(exc)))


CONNECTION_HINT = (
    " If the channel works elsewhere, another device may be using your connection: "
    "most lines allow only one stream at a time."
)
REFUSED_HINT = (
    " Another device may be using your connection (most lines allow only one stream "
    "at a time), or the account may have expired."
)
_REFUSED = re.compile(r"40[13]|429|458|forbidden|too many|max.connections")


def friendly_error(detail: str | None) -> str:
    """Turn a player error into a message for people. Never shows credentials."""
    text = redact(detail or "").lower()
    log.warning("Playback error: %s", redact(detail or "unknown"))
    if _REFUSED.search(text):
        return "The server refused the stream." + REFUSED_HINT
    if any(k in text for k in ("404", "not found")):
        return "This channel is not available right now."
    if any(k in text for k in ("timeout", "timed out", "connection", "network", "resolve")):
        return "Couldn't connect to the stream. Check your internet connection." + CONNECTION_HINT
    return "This channel couldn't be played." + CONNECTION_HINT
