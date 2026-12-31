"""Local SQLite catalogue: categories, live channels, movies and series, with FTS5 search.

Lines carry 70k+ movies, so the UI never holds a whole catalogue. It browses one category
at a time with :meth:`Catalogue.items_in_category` and searches with :meth:`Catalogue.search`.
:meth:`Catalogue.sync` refreshes one kind of content in a single transaction, so a failed
sync leaves the previous data in place.

Blocking SQLite work runs in a worker thread via ``asyncio.to_thread``; one connection is
shared and guarded by a lock.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from platformdirs import user_data_path

from iptv_core.client import XtreamClient
from iptv_core.credentials import Credentials
from iptv_core.models import Category, LiveChannel, Movie, Series, XtreamModel

Kind = Literal["live", "movie", "series"]
Item = LiveChannel | Movie | Series

KINDS: tuple[Kind, ...] = ("live", "movie", "series")
CATALOGUE_TTL = timedelta(hours=12)
APP_NAME = "open-iptv-player"
SYNC_CONCURRENCY = 4


@dataclass(frozen=True)
class _Spec:
    table: str
    id_column: str
    model: type[XtreamModel]
    columns: tuple[str, ...]


def _spec(table: str, id_column: str, model: type[XtreamModel]) -> _Spec:
    return _Spec(table, id_column, model, tuple(model.model_fields))


_SPECS: dict[Kind, _Spec] = {
    "live": _spec("live_channels", "stream_id", LiveChannel),
    "movie": _spec("movies", "stream_id", Movie),
    "series": _spec("series", "series_id", Series),
}


def default_path(account: Credentials | None = None) -> Path:
    """Catalogue file in the per-user data folder (created if missing).

    With ``account``, each server and username gets its own file, so signing in to a
    different line never shows the previous line's channels. The name is a hash: no URL
    or username appears on disk.
    """
    folder = user_data_path(APP_NAME, appauthor=False, ensure_exists=True)
    if account is None:
        return folder / "catalogue.sqlite3"
    key = f"{account.server_url}|{account.username}".encode()
    return folder / f"catalogue-{hashlib.sha256(key).hexdigest()[:16]}.sqlite3"


def _schema() -> str:
    parts = [
        "CREATE TABLE IF NOT EXISTS sync_state (kind TEXT PRIMARY KEY, synced_at REAL NOT NULL);",
        "CREATE TABLE IF NOT EXISTS categories (kind TEXT NOT NULL, category_id TEXT NOT NULL,"
        " category_name TEXT NOT NULL, parent_id INTEGER, position INTEGER NOT NULL,"
        " is_adult INTEGER NOT NULL DEFAULT 0,"
        " PRIMARY KEY (kind, category_id));",
        # One row per name per kind; kind and item_id are stored, not tokenised.
        "CREATE VIRTUAL TABLE IF NOT EXISTS search_index USING fts5("
        "name, kind UNINDEXED, item_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2');",
    ]
    for spec in _SPECS.values():
        # An item can be listed in several categories, so the key is (category, item).
        cols = ", ".join(c for c in spec.columns if c != "category_id")
        parts.append(
            f"CREATE TABLE IF NOT EXISTS {spec.table} (category_id TEXT NOT NULL,"
            f" position INTEGER NOT NULL, {cols},"
            f" PRIMARY KEY (category_id, {spec.id_column}));"
        )
        parts.append(
            f"CREATE INDEX IF NOT EXISTS {spec.table}_by_id ON {spec.table} ({spec.id_column});"
        )
    return "\n".join(parts)


def _fts_query(text: str) -> str | None:
    """Turn free text into a safe FTS5 prefix query: every word must match a word start."""
    words = re.findall(r"\w+", text)
    if not words:
        return None
    return " ".join(f'"{w}"*' for w in words)


class Catalogue:
    def __init__(
        self,
        path: Path | str | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = sqlite3.connect(
            str(path) if path is not None else default_path(),
            check_same_thread=False,
            isolation_level=None,  # transactions are explicit
        )
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock:
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.executescript(_schema())
            columns = {r["name"] for r in self._db.execute("PRAGMA table_info(categories)")}
            if "is_adult" not in columns:  # a catalogue saved by an earlier version
                self._db.execute(
                    "ALTER TABLE categories ADD COLUMN is_adult INTEGER NOT NULL DEFAULT 0"
                )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- Reading --------------------------------------------------------------------

    async def categories(self, kind: Kind) -> list[Category]:
        rows = await self._query(
            "SELECT category_id, category_name, parent_id, is_adult FROM categories"
            " WHERE kind = ? ORDER BY position",
            (kind,),
        )
        return [Category.model_validate(dict(r)) for r in rows]

    async def items_in_category(
        self, kind: Kind, category_id: str, limit: int = 200, offset: int = 0
    ) -> list[Item]:
        spec = _SPECS[kind]
        rows = await self._query(
            f"SELECT * FROM {spec.table} WHERE category_id = ? ORDER BY position LIMIT ? OFFSET ?",
            (category_id, limit, offset),
        )
        return [self._to_item(kind, r) for r in rows]

    async def ranked_movies(
        self,
        order: Literal["added", "rating"],
        limit: int = 120,
        offset: int = 0,
        exclude_categories: Sequence[str] = (),
    ) -> list[Movie]:
        """Movies across all categories: newest added first, or best rated first.

        A film listed in any of ``exclude_categories`` is left out of every category.
        Only the top ``limit`` rows are built, never the whole catalogue (rule 3). Ratings
        outside 1-10 are provider noise and are skipped; titles without a poster come last.
        """
        if order == "added":
            where, by = "CAST(added AS INTEGER) > 0", "CAST(added AS INTEGER) DESC"
        else:
            where = "CAST(rating AS REAL) BETWEEN 1 AND 10"
            by = "CAST(rating AS REAL) DESC, CAST(added AS INTEGER) DESC"
        if exclude_categories:
            marks = ", ".join("?" * len(exclude_categories))
            where += (
                " AND stream_id NOT IN (SELECT stream_id FROM movies"
                f" WHERE category_id IN ({marks}))"
            )
        rows = await self._query(
            f"SELECT * FROM movies WHERE {where} GROUP BY stream_id"
            f" ORDER BY (stream_icon IS NULL OR stream_icon = ''), {by} LIMIT ? OFFSET ?",
            (*exclude_categories, limit, offset),
        )
        return [m for m in (self._to_item("movie", r) for r in rows) if isinstance(m, Movie)]

    async def movies_listed_in(
        self, category_ids: Sequence[str], stream_ids: Sequence[int]
    ) -> set[int]:
        """Which of ``stream_ids`` are also listed in any of ``category_ids``."""
        if not category_ids or not stream_ids:
            return set()
        cats = ", ".join("?" * len(category_ids))
        ids = ", ".join("?" * len(stream_ids))
        rows = await self._query(
            f"SELECT DISTINCT stream_id FROM movies WHERE category_id IN ({cats})"
            f" AND stream_id IN ({ids})",
            (*category_ids, *stream_ids),
        )
        return {int(r["stream_id"]) for r in rows}

    async def search(self, text: str, kinds: Iterable[Kind] = KINDS, limit: int = 50) -> list[Item]:
        """Best matches first. Every word in ``text`` must prefix-match a word in the name."""
        query = _fts_query(text)
        kinds = tuple(kinds)
        if query is None or not kinds:
            return []
        marks = ", ".join("?" * len(kinds))
        hits = await self._query(
            "SELECT kind, item_id FROM search_index"
            f" WHERE search_index MATCH ? AND kind IN ({marks}) ORDER BY rank LIMIT ?",
            (query, *kinds, limit),
        )
        return await asyncio.to_thread(self._load_hits, [(h["kind"], h["item_id"]) for h in hits])

    async def synced_at(self, kind: Kind) -> float | None:
        rows = await self._query("SELECT synced_at FROM sync_state WHERE kind = ?", (kind,))
        return float(rows[0]["synced_at"]) if rows else None

    async def is_stale(self, kind: Kind, ttl: timedelta = CATALOGUE_TTL) -> bool:
        synced = await self.synced_at(kind)
        return synced is None or self._clock() - synced >= ttl.total_seconds()

    # ---- Writing --------------------------------------------------------------------

    async def sync(
        self,
        client: XtreamClient,
        kinds: Iterable[Kind] = KINDS,
        on_progress: Callable[[SyncProgress], None] | None = None,
    ) -> None:
        """Fetch categories, then each category's items, and replace the stored kind.

        Each kind is written in one transaction after all its requests succeed.
        ``on_progress`` is called after each category arrives (the total is known once the
        category list is in), so a screen can show how far a first load has got.
        """
        for kind in kinds:
            categories, items = await _fetch(client, kind, on_progress)
            await self.store(kind, categories, items)

    async def store(
        self, kind: Kind, categories: Sequence[Category], items: dict[str, Sequence[Item]]
    ) -> None:
        """Replace everything stored for ``kind``. ``items`` maps category_id to its items."""
        await asyncio.to_thread(self._store, kind, categories, items)

    # ---- Blocking helpers (run in a worker thread) ----------------------------------

    async def _query(self, sql: str, params: Sequence[Any]) -> list[sqlite3.Row]:
        def run() -> list[sqlite3.Row]:
            with self._lock:
                return self._db.execute(sql, params).fetchall()

        return await asyncio.to_thread(run)

    def _to_item(self, kind: Kind, row: sqlite3.Row) -> Item:
        model = _SPECS[kind].model.model_validate(dict(row))
        assert isinstance(model, LiveChannel | Movie | Series)
        return model

    def _load_hits(self, hits: list[tuple[Kind, int]]) -> list[Item]:
        out: list[Item] = []
        with self._lock:
            for kind, item_id in hits:
                spec = _SPECS[kind]
                row = self._db.execute(
                    f"SELECT * FROM {spec.table} WHERE {spec.id_column} = ? LIMIT 1",
                    (item_id,),
                ).fetchone()
                if row is not None:
                    out.append(self._to_item(kind, row))
        return out

    def _store(
        self, kind: Kind, categories: Sequence[Category], items: dict[str, Sequence[Item]]
    ) -> None:
        spec = _SPECS[kind]
        cols = ("category_id", "position", *(c for c in spec.columns if c != "category_id"))
        insert = (
            f"INSERT OR IGNORE INTO {spec.table} ({', '.join(cols)})"
            f" VALUES ({', '.join('?' * len(cols))})"
        )
        with self._lock:
            db = self._db
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM categories WHERE kind = ?", (kind,))
                db.executemany(
                    "INSERT OR IGNORE INTO categories"
                    " (kind, category_id, category_name, parent_id, position, is_adult)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        (kind, c.category_id, c.category_name, c.parent_id, i, int(c.is_adult))
                        for i, c in enumerate(categories)
                    ),
                )
                db.execute(f"DELETE FROM {spec.table}")
                for category_id, rows in items.items():
                    db.executemany(
                        insert,
                        (
                            (category_id, pos, *(getattr(item, c) for c in cols[2:]))
                            for pos, item in enumerate(rows)
                        ),
                    )
                db.execute("DELETE FROM search_index WHERE kind = ?", (kind,))
                db.execute(
                    "INSERT INTO search_index (name, kind, item_id)"
                    f" SELECT name, ?, {spec.id_column} FROM {spec.table}"
                    f" GROUP BY {spec.id_column}",
                    (kind,),
                )
                db.execute("INSERT OR REPLACE INTO sync_state VALUES (?, ?)", (kind, self._clock()))
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise


@dataclass(frozen=True)
class SyncProgress:
    """How far one kind's sync has got: categories fetched out of all, and items so far."""

    kind: Kind
    done: int
    total: int
    items: int


async def _fetch(
    client: XtreamClient,
    kind: Kind,
    on_progress: Callable[[SyncProgress], None] | None = None,
) -> tuple[list[Category], dict[str, Sequence[Item]]]:
    list_categories: Callable[[], Awaitable[list[Category]]]
    list_items: Callable[[str], Awaitable[Sequence[Item]]]
    if kind == "live":
        list_categories, list_items = client.live_categories, client.live_streams
    elif kind == "movie":
        list_categories, list_items = client.vod_categories, client.vod_streams
    else:
        list_categories, list_items = client.series_categories, client.series

    categories = await list_categories()
    gate = asyncio.Semaphore(SYNC_CONCURRENCY)
    done = 0
    count = 0
    if on_progress:
        on_progress(SyncProgress(kind, 0, len(categories), 0))

    async def one(category_id: str) -> Sequence[Item]:
        nonlocal done, count
        async with gate:
            result = await list_items(category_id)
        done += 1
        count += len(result)
        if on_progress:
            on_progress(SyncProgress(kind, done, len(categories), count))
        return result

    results = await asyncio.gather(*(one(c.category_id) for c in categories))
    return categories, {c.category_id: r for c, r in zip(categories, results, strict=True)}
