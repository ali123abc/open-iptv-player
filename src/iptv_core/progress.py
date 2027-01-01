"""Watch progress for movies and episodes: resume positions and Continue Watching.

Kept in its own per-account SQLite file, apart from the catalogue cache, because the
cache is disposable and progress is user data (ADR 0012). Rules carried over from the
earlier prototype: positions under 30 s are not worth resuming, and anything past 95%
counts as finished, so it is cleared instead of resuming seconds before the credits.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_path

from iptv_core.credentials import Credentials

APP_NAME = "open-iptv-player"
MIN_POSITION_SECS = 30.0
FINISHED_RATIO = 0.95
MAX_ENTRIES = 400

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS progress (key TEXT PRIMARY KEY, position REAL NOT NULL,"
    " duration REAL NOT NULL, updated_at REAL NOT NULL);"
    "CREATE INDEX IF NOT EXISTS progress_by_time ON progress (updated_at);"
    # An episode id says nothing about its series, so the player records the link.
    "CREATE TABLE IF NOT EXISTS progress_series (key TEXT PRIMARY KEY,"
    " series_id INTEGER NOT NULL);"
    # Finished or marked by hand. Kept apart from progress so a tick survives having no
    # resume point; starting it again (past 30 s) takes the tick off.
    "CREATE TABLE IF NOT EXISTS watched (key TEXT PRIMARY KEY, marked_at REAL NOT NULL);"
)


def movie_key(stream_id: int) -> str:
    return f"movie:{stream_id}"


def episode_key(episode_id: int) -> str:
    return f"episode:{episode_id}"


@dataclass(frozen=True)
class Progress:
    key: str
    position: float
    duration: float
    updated_at: float

    @property
    def fraction(self) -> float:
        """Share watched, 0-1, for progress bars. 0 when the duration is unknown."""
        return min(self.position / self.duration, 1.0) if self.duration > 0 else 0.0


def default_path(account: Credentials | None = None) -> Path:
    """Progress file in the per-user data folder, one per server and username.

    The name is a hash, so no URL or username appears on disk.
    """
    folder = user_data_path(APP_NAME, appauthor=False, ensure_exists=True)
    if account is None:
        return folder / "progress.sqlite3"
    key = f"{account.server_url}|{account.username}".encode()
    return folder / f"progress-{hashlib.sha256(key).hexdigest()[:16]}.sqlite3"


class ProgressStore:
    """Pass ``default_path(account)`` as ``path`` so each account keeps its own progress."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        clock: Callable[[], float] = time.time,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self._db = sqlite3.connect(
            str(path) if path is not None else default_path(), check_same_thread=False
        )
        self._lock = threading.Lock()
        self._clock = clock
        self._max = max_entries
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    async def save(self, key: str, position: float, duration: float) -> None:
        """Record where playback reached; called every few seconds and on stop.

        Under 30 s nothing is stored. Past 95% (with a known duration) the entry is
        removed, so finished items leave Continue Watching. Pass the duration the player
        reports: provider durations are often missing or wrong. Non-finite values from
        the player are ignored rather than raised, so progress never breaks playback.
        """
        if not (math.isfinite(position) and math.isfinite(duration)):
            return
        if position < MIN_POSITION_SECS:
            return
        if duration > 0 and position / duration > FINISHED_RATIO:
            await self.mark_watched(key)
            return
        now = self._clock()

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT INTO progress (key, position, duration, updated_at)"
                    " VALUES (?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET"
                    " position = excluded.position, duration = excluded.duration,"
                    " updated_at = excluded.updated_at",
                    (key, position, max(duration, 0.0), now),
                )
                self._db.execute("DELETE FROM watched WHERE key = ?", (key,))  # started again
                self._db.execute(
                    "DELETE FROM progress WHERE key NOT IN"
                    " (SELECT key FROM progress ORDER BY updated_at DESC LIMIT ?)",
                    (self._max,),
                )
                self._db.execute(
                    "DELETE FROM progress_series WHERE key NOT IN (SELECT key FROM progress)"
                )

        await asyncio.to_thread(run)

    async def get(self, key: str) -> Progress | None:
        """Where to resume ``key``, or ``None`` to start from the beginning."""
        rows = await self._rows("SELECT * FROM progress WHERE key = ?", (key,))
        return rows[0] if rows else None

    async def recent(self, limit: int = 20) -> list[Progress]:
        """Unfinished items, most recently watched first, for Continue Watching."""
        return await self._rows(
            "SELECT * FROM progress ORDER BY updated_at DESC, rowid DESC LIMIT ?", (limit,)
        )

    async def link_series(self, key: str, series_id: int) -> None:
        """Remember which series an episode belongs to, for Continue watching."""

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT OR REPLACE INTO progress_series (key, series_id) VALUES (?, ?)",
                    (key, series_id),
                )

        await asyncio.to_thread(run)

    async def series_of(self, keys: list[str]) -> dict[str, int]:
        """The series of each episode key that has a recorded link."""

        def run() -> list[tuple[str, int]]:
            with self._lock:
                rows = self._db.execute("SELECT key, series_id FROM progress_series").fetchall()
            return [(k, s) for k, s in rows if k in wanted]

        wanted = set(keys)
        return dict(await asyncio.to_thread(run))

    async def mark_watched(self, key: str) -> None:
        """Tick ``key`` as watched and take it off Continue Watching."""
        now = self._clock()

        def run() -> None:
            with self._lock, self._db:
                self._db.execute("DELETE FROM progress WHERE key = ?", (key,))
                self._db.execute("DELETE FROM progress_series WHERE key = ?", (key,))
                self._db.execute(
                    "INSERT INTO watched (key, marked_at) VALUES (?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET marked_at = excluded.marked_at",
                    (key, now),
                )

        await asyncio.to_thread(run)

    async def mark_unwatched(self, key: str) -> None:
        """Remove the tick and any resume point, so ``key`` is as if never played."""

        def run() -> None:
            with self._lock, self._db:
                self._db.execute("DELETE FROM watched WHERE key = ?", (key,))
                self._db.execute("DELETE FROM progress WHERE key = ?", (key,))
                self._db.execute("DELETE FROM progress_series WHERE key = ?", (key,))

        await asyncio.to_thread(run)

    async def is_watched(self, key: str) -> bool:
        return key in await self.watched_among([key])

    async def watched_among(self, keys: list[str]) -> set[str]:
        """Which of ``keys`` carry a watched tick."""
        if not keys:
            return set()

        def run() -> set[str]:
            found: set[str] = set()
            with self._lock:
                for i in range(0, len(keys), 500):  # stays under SQLite's variable limit
                    chunk = keys[i : i + 500]
                    marks = ",".join("?" * len(chunk))  # placeholders only; values are bound
                    sql = f"SELECT key FROM watched WHERE key IN ({marks})"  # noqa: S608
                    found.update(r[0] for r in self._db.execute(sql, chunk).fetchall())
            return found

        return await asyncio.to_thread(run)

    async def clear(self, key: str) -> None:
        def run() -> None:
            with self._lock, self._db:
                self._db.execute("DELETE FROM progress WHERE key = ?", (key,))
                self._db.execute("DELETE FROM progress_series WHERE key = ?", (key,))

        await asyncio.to_thread(run)

    async def _rows(self, sql: str, params: tuple[object, ...]) -> list[Progress]:
        def run() -> list[Progress]:
            with self._lock:
                cur = self._db.execute(sql, params)
                return [Progress(r[0], r[1], r[2], r[3]) for r in cur.fetchall()]

        return await asyncio.to_thread(run)
