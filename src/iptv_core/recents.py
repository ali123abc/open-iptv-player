"""Recently watched channels, movies and series, per account, newest first.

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
from typing import Literal

from pydantic import ValidationError

from iptv_core.favourites import default_path
from iptv_core.models import LiveChannel, Movie, Series

log = logging.getLogger(__name__)

KEEP = 30
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS recent_live (stream_id INTEGER PRIMARY KEY,"
    " item TEXT NOT NULL, watched_at REAL NOT NULL);"
    "CREATE TABLE IF NOT EXISTS recent_vod (kind TEXT NOT NULL, item_id INTEGER NOT NULL,"
    " item TEXT NOT NULL, watched_at REAL NOT NULL, PRIMARY KEY (kind, item_id));"
)
VodKind = Literal["movie", "series"]
_VOD_MODELS: dict[str, type[Movie] | type[Series]] = {"movie": Movie, "series": Series}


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
            columns = {r[1] for r in self._db.execute("PRAGMA table_info(recent_vod)")}
            if "note" not in columns:  # files from before the episode note was kept
                self._db.execute("ALTER TABLE recent_vod ADD COLUMN note TEXT")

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

    async def record_title(self, item: Movie | Series, note: str | None = None) -> None:
        """Put a movie or series at the top of its list, dropping the oldest past the limit.

        ``note`` is a short line shown under the title, such as the episode being watched.
        """
        kind: VodKind = "movie" if isinstance(item, Movie) else "series"
        ident = item.stream_id if isinstance(item, Movie) else item.series_id
        row = (kind, ident, item.model_dump_json(), self._clock(), note)

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO recent_vod"
                    " (kind, item_id, item, watched_at, note) VALUES (?, ?, ?, ?, ?)",
                    row,
                )
                self._db.execute(
                    "DELETE FROM recent_vod WHERE kind = ? AND item_id NOT IN (SELECT item_id"
                    " FROM recent_vod WHERE kind = ? ORDER BY watched_at DESC LIMIT ?)",
                    (kind, kind, self._keep),
                )

        await asyncio.to_thread(run)

    async def notes(self, kind: VodKind) -> dict[int, str]:
        """The note kept with each recent title, by movie or series id."""

        def run() -> list[tuple[int, str]]:
            with self._lock:
                return [
                    (r[0], r[1])
                    for r in self._db.execute(
                        "SELECT item_id, note FROM recent_vod WHERE kind = ? AND note IS NOT NULL",
                        (kind,),
                    )
                ]

        return dict(await asyncio.to_thread(run))

    async def titles(self, kind: VodKind) -> list[Movie | Series]:
        """Movies or series last watched, newest first."""

        def run() -> list[str]:
            with self._lock:
                rows = self._db.execute(
                    "SELECT item FROM recent_vod WHERE kind = ? ORDER BY watched_at DESC", (kind,)
                ).fetchall()
            return [r[0] for r in rows]

        found: list[Movie | Series] = []
        for data in await asyncio.to_thread(run):
            try:
                found.append(_VOD_MODELS[kind].model_validate_json(data))
            except ValidationError:
                log.warning("Skipping a recent %s that no longer loads", kind)
        return found

    async def forget_channel(self, channel: LiveChannel) -> None:
        """Take ``channel`` off the list. Resume points and favourites are left alone."""

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "DELETE FROM recent_live WHERE stream_id = ?", (channel.stream_id,)
                )

        await asyncio.to_thread(run)

    async def forget_title(self, item: Movie | Series) -> None:
        """Take a movie or series off the list. Resume points and favourites are left alone."""
        kind: VodKind = "movie" if isinstance(item, Movie) else "series"
        ident = item.stream_id if isinstance(item, Movie) else item.series_id

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "DELETE FROM recent_vod WHERE kind = ? AND item_id = ?", (kind, ident)
                )

        await asyncio.to_thread(run)
