"""Recently watched live channels, per account, newest first.

Kept in the same per-account library file as favourites (``favourites.default_path``).
Each entry stores the channel itself, so the list shows before the catalogue syncs.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from iptv_core.favourites import default_path
from iptv_core.models import LiveChannel

log = logging.getLogger(__name__)

KEEP = 30
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS recent_live (stream_id INTEGER PRIMARY KEY,"
    " item TEXT NOT NULL, watched_at REAL NOT NULL);"
)


class Recents:
    """Pass ``favourites.default_path(account)`` so each account keeps its own list."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        clock: Callable[[], float] = time.time,
        keep: int = KEEP,
    ) -> None:
        self._db = sqlite3.connect(str(path or default_path()), check_same_thread=False)
        self._lock = threading.Lock()
        self._clock = clock
        self._keep = keep
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    async def record(self, channel: LiveChannel) -> None:
        """Put ``channel`` at the top, dropping the oldest past the limit."""
        row = (channel.stream_id, channel.model_dump_json(), self._clock())

        def run() -> None:
            with self._lock, self._db:
                self._db.execute("INSERT OR REPLACE INTO recent_live VALUES (?, ?, ?)", row)
                self._db.execute(
                    "DELETE FROM recent_live WHERE stream_id NOT IN (SELECT stream_id"
                    " FROM recent_live ORDER BY watched_at DESC LIMIT ?)",
                    (self._keep,),
                )

        await asyncio.to_thread(run)

    async def channels(self) -> list[LiveChannel]:
        def run() -> list[str]:
            with self._lock:
                rows = self._db.execute(
                    "SELECT item FROM recent_live ORDER BY watched_at DESC"
                ).fetchall()
            return [r[0] for r in rows]

        found: list[LiveChannel] = []
        for data in await asyncio.to_thread(run):
            try:
                found.append(LiveChannel.model_validate_json(data))
            except ValidationError:
                log.warning("Skipping a recent channel that no longer loads")
        return found
