"""Favourite channels, movies and series, per account.

Kept in the per-account library file, apart from the disposable catalogue cache. Each
favourite stores the item itself, so the Favourites list shows even before the cache is
synced, or after a provider renames a category.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from platformdirs import user_data_path
from pydantic import ValidationError

from iptv_core.credentials import Credentials
from iptv_core.models import LiveChannel, Movie, Series

APP_NAME = "open-iptv-player"
log = logging.getLogger(__name__)
Kind = Literal["live", "movie", "series"]
Item = LiveChannel | Movie | Series

_MODELS: dict[str, type[Item]] = {"live": LiveChannel, "movie": Movie, "series": Series}
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS favourites (kind TEXT NOT NULL, item_id INTEGER NOT NULL,"
    " item TEXT NOT NULL, added_at REAL NOT NULL, PRIMARY KEY (kind, item_id));"
)


def kind_of(item: Item) -> Kind:
    if isinstance(item, LiveChannel):
        return "live"
    return "movie" if isinstance(item, Movie) else "series"


def item_id(item: Item) -> int:
    return item.series_id if isinstance(item, Series) else item.stream_id


def default_path(account: Credentials | None = None) -> Path:
    """Library file in the per-user data folder, one per server and username (hashed)."""
    folder = user_data_path(APP_NAME, appauthor=False, ensure_exists=True)
    if account is None:
        return folder / "library.sqlite3"
    key = f"{account.server_url}|{account.username}".encode()
    return folder / f"library-{hashlib.sha256(key).hexdigest()[:16]}.sqlite3"


class Favourites:
    """Pass ``default_path(account)`` so each account keeps its own favourites."""

    def __init__(
        self, path: Path | str | None = None, *, clock: Callable[[], float] = time.time
    ) -> None:
        self._db = sqlite3.connect(str(path or default_path()), check_same_thread=False)
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    async def add(self, item: Item) -> None:
        row = (kind_of(item), item_id(item), item.model_dump_json(), self._clock())
        await self._write("INSERT OR REPLACE INTO favourites VALUES (?, ?, ?, ?)", row)

    async def remove(self, kind: Kind, item_id: int) -> None:
        await self._write("DELETE FROM favourites WHERE kind = ? AND item_id = ?", (kind, item_id))

    async def toggle(self, item: Item) -> bool:
        """Add or remove ``item``; returns whether it is a favourite now."""
        key = (kind_of(item), item_id(item))
        row = (*key, item.model_dump_json(), self._clock())

        def run() -> bool:
            with self._lock, self._db:
                gone = self._db.execute(
                    "DELETE FROM favourites WHERE kind = ? AND item_id = ?", key
                ).rowcount
                if gone:
                    return False
                self._db.execute("INSERT INTO favourites VALUES (?, ?, ?, ?)", row)
                return True

        return await asyncio.to_thread(run)

    async def ids(self, kind: Kind) -> set[int]:
        rows = await self._read("SELECT item_id FROM favourites WHERE kind = ?", (kind,))
        return {int(r[0]) for r in rows}

    async def items(self, kind: Kind) -> list[Item]:
        """Favourites of one kind, most recently added first."""
        rows = await self._read(
            "SELECT item FROM favourites WHERE kind = ? ORDER BY added_at DESC, rowid DESC",
            (kind,),
        )
        found: list[Item] = []
        for (data,) in rows:
            try:
                found.append(_MODELS[kind].model_validate_json(data))
            except ValidationError:
                # One unreadable row (an older format) must not hide the rest.
                log.warning("Skipping a saved %s favourite that no longer loads", kind)
        return found

    async def _write(self, sql: str, params: tuple[object, ...]) -> None:
        def run() -> None:
            with self._lock, self._db:
                self._db.execute(sql, params)

        await asyncio.to_thread(run)

    async def _read(self, sql: str, params: tuple[object, ...]) -> list[tuple[Any, ...]]:
        def run() -> list[tuple[Any, ...]]:
            with self._lock:
                return self._db.execute(sql, params).fetchall()

        return await asyncio.to_thread(run)
