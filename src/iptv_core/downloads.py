"""Offline downloads of films and episodes (ADR 0016).

The download list lives in its own per-account SQLite file. It stores **no stream
address**: addresses contain the account's username and password, so the manager asks
the caller for one only at the moment a transfer starts and never keeps it.

A line usually allows one connection (CLAUDE.md rule 5), so the manager can be paused:
:meth:`DownloadManager.pause` stops the transfer and closes its connection, keeping the
partly written file so :meth:`DownloadManager.resume` carries on with an HTTP ``Range``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import shutil
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

import httpx
from platformdirs import user_data_path

from iptv_core.credentials import Credentials
from iptv_core.redact import redact

log = logging.getLogger(__name__)

APP_NAME = "open-iptv-player"
SPACE_MARGIN = 200 * 1024 * 1024
"""Free space to leave untouched on the disk, on top of the file itself."""
_SAFE_EXT = re.compile(r"^[a-z0-9]{1,5}$")

Kind = Literal["movie", "episode"]
Status = Literal["queued", "downloading", "paused", "done", "failed"]

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS downloads (key TEXT PRIMARY KEY, kind TEXT NOT NULL,"
    " stream_id INTEGER NOT NULL, ext TEXT NOT NULL, title TEXT NOT NULL,"
    " series_id INTEGER, status TEXT NOT NULL, bytes_done INTEGER NOT NULL DEFAULT 0,"
    " bytes_total INTEGER NOT NULL DEFAULT 0, error TEXT, added_at REAL NOT NULL);"
)


_SELECT = (
    "SELECT key, kind, stream_id, ext, title, status, bytes_done, bytes_total, series_id,"
    " error, added_at FROM downloads"
)


class DownloadError(Exception):
    """A transfer failed. The message never contains a stream address."""


@dataclass(frozen=True)
class Download:
    key: str
    kind: Kind
    stream_id: int
    ext: str
    title: str
    status: Status
    bytes_done: int = 0
    bytes_total: int = 0
    series_id: int | None = None
    error: str | None = None
    added_at: float = 0.0

    @property
    def fraction(self) -> float:
        return min(self.bytes_done / self.bytes_total, 1.0) if self.bytes_total > 0 else 0.0

    @property
    def filename(self) -> str:
        return f"{self.kind}-{self.stream_id}.{self.ext}"


def download_key(kind: Kind, stream_id: int) -> str:
    return f"{kind}:{stream_id}"


def default_folder(account: Credentials | None = None) -> Path:
    base = user_data_path(APP_NAME, appauthor=False, ensure_exists=True) / "downloads"
    if account is None:
        return base
    key = f"{account.server_url}|{account.username}".encode()
    return base / hashlib.sha256(key).hexdigest()[:16]


def default_db_path(account: Credentials) -> Path:
    key = f"{account.server_url}|{account.username}".encode()
    folder = user_data_path(APP_NAME, appauthor=False, ensure_exists=True)
    return folder / f"downloads-{hashlib.sha256(key).hexdigest()[:16]}.sqlite3"


class DownloadStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], float] = time.time) -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self._clock = clock
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    async def add(
        self, kind: Kind, stream_id: int, ext: str, title: str, series_id: int | None = None
    ) -> Download:
        """Queue a download, or return the existing one for the same title."""
        if not _SAFE_EXT.match(ext):
            ext = "mp4"
        key = download_key(kind, stream_id)
        now = self._clock()

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO downloads (key, kind, stream_id, ext, title,"
                    " series_id, status, added_at) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
                    (key, kind, stream_id, ext, title, series_id, now),
                )

        await asyncio.to_thread(run)
        found = await self.get(key)
        assert found is not None
        return found

    async def get(self, key: str) -> Download | None:
        rows = await self._rows(_SELECT + " WHERE key = ?", (key,))
        return rows[0] if rows else None

    async def all(self) -> list[Download]:
        return await self._rows(_SELECT + " ORDER BY added_at, rowid", ())

    async def update(self, key: str, **fields: object) -> None:
        allowed = {"status", "bytes_done", "bytes_total", "error"}
        if not fields or not set(fields) <= allowed:
            raise ValueError("unsupported download fields")
        sets = ", ".join(f"{name} = ?" for name in fields)

        def run() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE downloads SET " + sets + " WHERE key = ?",  # noqa: S608
                    (*fields.values(), key),
                )

        await asyncio.to_thread(run)

    async def delete(self, key: str) -> None:
        def run() -> None:
            with self._lock, self._db:
                self._db.execute("DELETE FROM downloads WHERE key = ?", (key,))

        await asyncio.to_thread(run)

    async def _rows(self, sql: str, params: tuple[object, ...]) -> list[Download]:
        def run() -> list[Download]:
            with self._lock:
                return [Download(*r) for r in self._db.execute(sql, params).fetchall()]

        return await asyncio.to_thread(run)


async def fetch(
    http: httpx.AsyncClient,
    url: str,
    part: Path,
    on_progress: Callable[[int, int], None],
    *,
    free_space: Callable[[Path], int] | None = None,
) -> None:
    """Download ``url`` into ``part``, continuing from what is already there.

    Raises :class:`DownloadError` (without the address in the message) on failure.
    ``on_progress(done, total)`` runs after every chunk; ``total`` is 0 when unknown.
    Cancelling the task closes the connection and keeps the partial file.
    """
    start = await asyncio.to_thread(_size, part)
    headers = {"Range": f"bytes={start}-"} if start else {}
    try:
        async with http.stream("GET", url, headers=headers, follow_redirects=True) as resp:
            if resp.status_code == 416 and start:  # nothing left: the file was complete
                on_progress(start, start)
                return
            if resp.status_code in (401, 403, 404, 429, 458):
                raise DownloadError(f"The server refused the download (HTTP {resp.status_code}).")
            if resp.status_code >= 400:
                raise DownloadError(f"Server returned HTTP {resp.status_code}.")
            ctype = resp.headers.get("content-type", "").lower()
            if ctype.startswith(("text/", "application/json")):
                raise DownloadError(
                    "The server answered with a page instead of a video. Another device may "
                    "be using your connection, or the account may have expired."
                )
            if start and resp.status_code != 206:  # server ignored Range: begin again
                start = 0
            length = int(resp.headers.get("content-length") or 0)
            total = start + length if length else 0
            if total:
                free = (free_space or _free_space)(part.parent)
                if total - start + SPACE_MARGIN > free:
                    raise DownloadError("Not enough free disk space for this download.")
            with part.open("ab" if start else "wb") as out:
                done = start
                async for chunk in resp.aiter_bytes():
                    await asyncio.to_thread(out.write, chunk)
                    done += len(chunk)
                    on_progress(done, total)
            if done == 0:
                raise DownloadError("The server sent an empty file. Try again in a moment.")
            if total and done < total:
                raise DownloadError("The connection dropped before the download finished.")
    except httpx.HTTPError as exc:
        raise DownloadError(f"Connection problem: {redact(str(exc))}") from None
    except OSError as exc:
        raise DownloadError(f"Could not write the file: {redact(str(exc))}") from None


def _size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def _free_space(folder: Path) -> int:
    return shutil.disk_usage(folder).free


class DownloadManager:
    """Runs queued downloads one at a time; can be paused while something plays."""

    def __init__(
        self,
        store: DownloadStore,
        folder: Path,
        url_for: Callable[[Download], str],
        http: httpx.AsyncClient,
        *,
        on_change: Callable[[], None] | None = None,
        free_space: Callable[[Path], int] | None = None,
        before_transfer: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._store, self._folder, self._url_for, self._http = store, folder, url_for, http
        self._on_change = on_change or (lambda: None)
        self._free_space = free_space
        self._before_transfer = before_transfer  # e.g. close a test stream first
        self._task: asyncio.Task[None] | None = None
        self._paused = False
        self._latest: Download | None = None
        folder.mkdir(parents=True, exist_ok=True)

    @property
    def busy(self) -> bool:
        """True while a transfer is using the line."""
        return self._task is not None and not self._task.done()

    def path_of(self, item: Download) -> Path:
        return self._folder / item.filename

    async def offline_path(self, kind: Kind, stream_id: int) -> Path | None:
        """The finished file for a title, or ``None`` if it isn't downloaded."""
        item = await self._store.get(download_key(kind, stream_id))
        if item and item.status == "done" and self.path_of(item).exists():
            return self.path_of(item)
        return None

    async def enqueue(
        self, kind: Kind, stream_id: int, ext: str, title: str, series_id: int | None = None
    ) -> Download:
        item = await self._store.add(kind, stream_id, ext, title, series_id)
        if item.status in ("failed", "paused"):
            await self._store.update(item.key, status="queued", error=None)
        self._kick()
        return item

    async def retry(self, key: str) -> None:
        await self._store.update(key, status="queued", error=None)
        self._kick()

    async def remove(self, key: str) -> None:
        """Delete a download and its file, stopping it first if it is running."""
        item = await self._store.get(key)
        if item is None:
            return
        was_paused = self._paused
        await self.pause()
        await self._store.delete(key)
        for path in (self.path_of(item), self.path_of(item).with_name(item.filename + ".part")):
            path.unlink(missing_ok=True)
        self._on_change()
        if not was_paused:  # stay paused if playback is using the connection
            await self.resume()

    async def wait_idle(self) -> None:
        """Wait until the running queue is empty (for tests and shutdown)."""
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def pause(self) -> None:
        """Stop the transfer and close its connection.

        Callers must await this before opening any stream (one connection per line).
        """
        self._paused = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def resume(self) -> None:
        self._paused = False
        for item in await self._store.all():
            if item.status in ("paused", "downloading"):  # "downloading": app closed mid-way
                await self._store.update(item.key, status="queued")
        self._kick()

    def _kick(self) -> None:
        if not self._paused and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while not self._paused:
            queue = [d for d in await self._store.all() if d.status in ("queued", "downloading")]
            if not queue:
                return
            if self._before_transfer is not None:
                await self._before_transfer()
            await self._one(queue[0])

    async def _one(self, item: Download) -> None:
        part = self.path_of(item).with_name(item.filename + ".part")
        await self._store.update(item.key, status="downloading", error=None)
        self._on_change()
        last = 0.0
        self._latest = None

        def progress(done: int, total: int) -> None:
            nonlocal last
            item_now = replace(item, bytes_done=done, bytes_total=total)
            self._latest = item_now
            if time.monotonic() - last > 0.5:
                last = time.monotonic()
                self._on_change()

        try:
            await fetch(
                self._http, self._url_for(item), part, progress, free_space=self._free_space
            )
        except asyncio.CancelledError:
            latest = self._latest
            if latest and latest.key == item.key:
                await asyncio.shield(
                    self._store.update(
                        item.key,
                        status="paused",
                        bytes_done=latest.bytes_done,
                        bytes_total=latest.bytes_total,
                    )
                )
            else:
                await asyncio.shield(self._store.update(item.key, status="paused"))
            self._on_change()
            raise
        except DownloadError as exc:
            log.warning("Download failed: %s", redact(str(exc)))
            await self._store.update(item.key, status="failed", error=str(exc))
        except Exception as exc:  # never leave a row stuck on "downloading"
            log.warning("Download failed unexpectedly: %s", redact(str(exc)))
            await self._store.update(
                item.key, status="failed", error="The download failed unexpectedly."
            )
        else:
            await asyncio.to_thread(part.replace, self.path_of(item))
            size = self.path_of(item).stat().st_size
            await self._store.update(
                item.key, status="done", bytes_done=size, bytes_total=size, error=None
            )
        self._on_change()
