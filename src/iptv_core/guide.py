"""Stored guide (EPG): download an XMLTV file, keep a short window, answer now/next.

The guide is optional and never blocks playback (rule 6). ``refresh`` raises
``GuideError`` for any failure, with a message safe to log (the URL is redacted, as an
XMLTV URL can carry an account's credentials). ``now_next`` never raises: an unknown
channel or an empty store gives ``(None, None)``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import secrets
import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import timedelta
from pathlib import Path
from typing import IO, Any
from urllib.parse import parse_qs, urlsplit

import httpx
from platformdirs import user_data_path

from iptv_core.epg import ChannelMatcher, GuideChannel, GuideError, Programme, parse_xmltv
from iptv_core.redact import redact

APP_NAME = "open-iptv-player"
GUIDE_TTL = timedelta(hours=6)
KEEP_PAST = timedelta(hours=2)
KEEP_AHEAD = timedelta(days=2)
MAX_DOWNLOAD = 400 * 1024 * 1024  # bytes; a guide this big is not one we want
DOWNLOAD_DEADLINE = 300.0  # seconds in all, however slowly the provider sends
FAILURE_BACKOFF = timedelta(hours=6)  # a source that failed is not asked again for this long

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS channels (id TEXT PRIMARY KEY, names TEXT NOT NULL);"
    "CREATE TABLE IF NOT EXISTS programmes (channel_id TEXT NOT NULL, start REAL NOT NULL,"
    " stop REAL NOT NULL, title TEXT NOT NULL, description TEXT);"
    "CREATE INDEX IF NOT EXISTS programmes_by_channel ON programmes (channel_id, start);"
    "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
)


def default_path() -> Path:
    """The guide is not tied to an account, so one file serves them all."""
    return user_data_path(APP_NAME, appauthor=False, ensure_exists=True) / "guide.sqlite3"


async def _download(client: httpx.AsyncClient, url: str, tmp: IO[bytes]) -> None:
    for _ in range(2):  # an empty body is sent now and then: ask again once
        tmp.seek(0)
        tmp.truncate()
        async with client.stream("GET", url, follow_redirects=True) as resp:
            if resp.status_code >= 400:
                raise GuideError(f"Guide source returned HTTP {resp.status_code}")
            async for chunk in resp.aiter_bytes():
                tmp.write(chunk)
                if tmp.tell() > MAX_DOWNLOAD:
                    raise GuideError("Guide download is too large")
        if tmp.tell():
            break


def _source_key(url: str) -> str:
    """The parts of a guide address that tell sources apart, without any password.

    Scheme, host, port, path and the account's user name. Every other query value (the
    password, tokens) is left out, so what is kept in the guide file can't be used to
    guess a secret, and a changed password does not count as a new source.
    """
    parts = urlsplit(url)
    user = parse_qs(parts.query).get("username", [""])[0]
    host = f"{(parts.hostname or '').lower()}:{parts.port or ''}"
    return f"{parts.scheme.lower()}://{host}{parts.path}|{user}"


@contextlib.contextmanager
def _spool() -> Iterator[IO[bytes]]:
    with tempfile.TemporaryFile() as tmp:
        yield tmp


class GuideStore:
    def __init__(
        self,
        path: Path | str | None = None,
        *,
        clock: Callable[[], float] = time.time,
        overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._db = sqlite3.connect(
            str(path or default_path()), check_same_thread=False, isolation_level=None
        )
        self._lock = threading.Lock()
        self._clock = clock
        self._overrides = dict(overrides or {})
        self._matcher: ChannelMatcher | None = None
        self._generation = 0
        with self._lock:
            self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- Refresh ----------------------------------------------------------------------

    def is_stale(self, ttl: timedelta = GUIDE_TTL, url: str | None = None) -> bool:
        """True when the guide is missing, older than ``ttl``, or came from another source.

        The URL is not stored (it can hold a password): only a salted fingerprint of it,
        so a different address or account is told apart from the one that was downloaded.
        """
        rows = self._run("SELECT value FROM state WHERE key = 'synced_at'", ())
        if not rows or self._clock() - float(rows[0][0]) >= ttl.total_seconds():
            return True
        return url is not None and not self.matches_source(url)

    def matches_source(self, url: str) -> bool:
        """False when the stored guide is known to come from a different address.

        A guide stored before sources were recorded is given the benefit of the doubt.
        """
        stored = self._state("source")
        return stored is None or stored == self._fingerprint(url)

    def recently_failed(self, url: str, backoff: timedelta = FAILURE_BACKOFF) -> bool:
        """True when this same source failed within ``backoff`` (so launches don't retry)."""
        failed_at, failed_source = self._state("failed_at"), self._state("failed_source")
        if failed_at is None or failed_source != self._fingerprint(url):
            return False
        return self._clock() - float(failed_at) < backoff.total_seconds()

    def _state(self, key: str) -> str | None:
        rows = self._run("SELECT value FROM state WHERE key = ?", (key,))
        return str(rows[0][0]) if rows else None

    def _fingerprint(self, url: str) -> str:
        salt = self._state("salt")
        if salt is None:
            salt = secrets.token_hex(16)
            with self._lock:
                self._db.execute("INSERT OR IGNORE INTO state VALUES ('salt', ?)", (salt,))
            salt = self._state("salt") or salt
        return hashlib.sha256(f"{salt}|{_source_key(url)}".encode()).hexdigest()[:24]

    def _note_failure(self, url: str) -> None:
        try:
            fingerprint = self._fingerprint(url)
            with self._lock:
                self._db.executemany(
                    "INSERT OR REPLACE INTO state VALUES (?, ?)",
                    [("failed_at", str(self._clock())), ("failed_source", fingerprint)],
                )
        except sqlite3.Error:
            pass  # remembering a failure is a courtesy; never fail because of it

    async def refresh(self, url: str, http: httpx.AsyncClient | None = None) -> None:
        """Download ``url`` and replace the stored guide. Raises ``GuideError`` only.

        An empty body is retried once, as Xtream load balancers sometimes send one.
        """
        try:
            await self._refresh(url, http)
        except GuideError:
            await asyncio.to_thread(self._note_failure, url)
            raise

    async def _refresh(self, url: str, http: httpx.AsyncClient | None) -> None:
        client = http or httpx.AsyncClient(timeout=60)
        try:
            with _spool() as tmp:
                async with asyncio.timeout(DOWNLOAD_DEADLINE):
                    await _download(client, url, tmp)
                tmp.seek(0)
                await asyncio.to_thread(self._store_from, tmp, url)
        except TimeoutError:
            raise GuideError("Guide download took too long") from None
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise GuideError(f"Guide download failed: {redact(str(exc))}") from None
        except GuideError:
            raise
        except Exception as exc:  # disk, database or anything unexpected: never the URL
            raise GuideError(f"Guide could not be saved: {type(exc).__name__}") from None
        finally:
            if http is None:
                await client.aclose()

    def _store_from(self, source: IO[bytes], url: str) -> None:
        self._store(source, self._fingerprint(url))  # off the event loop: it takes the lock

    def _store(self, source: IO[bytes], fingerprint: str) -> None:
        now = self._clock()
        low, high = now - KEEP_PAST.total_seconds(), now + KEEP_AHEAD.total_seconds()
        channels: list[tuple[str, str]] = []
        programmes: list[tuple[str, float, float, str, str | None]] = []
        for item in parse_xmltv(source):
            if isinstance(item, GuideChannel):
                channels.append((item.id, "\x1f".join(item.names)))
            elif item.stop > low and item.start < high:
                programmes.append(
                    (item.channel_id, item.start, item.stop, item.title, item.description)
                )
        with self._lock:
            db = self._db
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute("DELETE FROM channels")
                db.execute("DELETE FROM programmes")
                db.executemany("INSERT OR IGNORE INTO channels VALUES (?, ?)", channels)
                db.executemany("INSERT INTO programmes VALUES (?, ?, ?, ?, ?)", programmes)
                db.executemany(
                    "INSERT OR REPLACE INTO state VALUES (?, ?)",
                    [("synced_at", str(now)), ("source", fingerprint)],
                )
                db.execute("DELETE FROM state WHERE key IN ('failed_at', 'failed_source')")
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
            self._matcher = None
            self._generation += 1

    # ---- Lookup -----------------------------------------------------------------------

    def now_next(
        self, channel_name: str, at: float | None = None, epg_id: str | None = None
    ) -> tuple[Programme | None, Programme | None]:
        """What is on now and next on the provider channel called ``channel_name``.

        ``epg_id`` is the guide id the provider gives the channel, tried before the name.
        """
        try:
            channel_id = self._match(channel_name, epg_id)
            if channel_id is None:
                return None, None
            at = self._clock() if at is None else at
            rows = self._run(
                "SELECT channel_id, start, stop, title, description FROM programmes"
                " WHERE channel_id = ? AND stop > ? ORDER BY start LIMIT 2",
                (channel_id, at),
            )
        except sqlite3.Error:
            return None, None
        progs = [Programme(*row) for row in rows]  # columns match the dataclass order
        if progs and progs[0].start <= at:
            return progs[0], progs[1] if len(progs) > 1 else None
        return None, progs[0] if progs else None

    def window(
        self,
        channel_names: Iterable[str],
        start: float,
        end: float,
        epg_ids: Mapping[str, str] | None = None,
    ) -> dict[str, list[Programme]]:
        """Programmes overlapping ``[start, end)`` for each provider channel name.

        Names with no guide entry, or no programme in the window, are left out. Never
        raises: a database problem gives an empty result (rule 6). ``epg_ids`` maps a channel
        name to the guide id the provider gives it, which is tried before the name. Repeated
        names share one answer: use ``window_of`` when each channel needs its own.
        """
        entries = [(n, n, (epg_ids or {}).get(n)) for n in dict.fromkeys(channel_names)]
        return {str(k): v for k, v in self.window_of(entries, start, end).items()}

    def window_of(
        self,
        channels: Iterable[tuple[int | str, str, str | None]],
        start: float,
        end: float,
    ) -> dict[int | str, list[Programme]]:
        """Programmes overlapping ``[start, end)`` per channel, keyed by the caller's key.

        Each entry is ``(key, name, epg_id)``; the key is normally the stream id, so two
        channels with the same name are matched one by one. The guide id wins, then the name.
        Channels with no guide entry or no programme in the window are left out. Never raises.
        """
        if end <= start:
            return {}
        try:
            by_id: dict[str, list[int | str]] = {}
            for key, name, epg_id in channels:
                channel_id = self._match(name, epg_id)
                if channel_id is not None:
                    by_id.setdefault(channel_id, []).append(key)
            found: dict[int | str, list[Programme]] = {}
            ids = list(by_id)
            for i in range(0, len(ids), 500):  # stay under SQLite's variable limit
                chunk = ids[i : i + 500]
                marks = ",".join("?" * len(chunk))
                sql = (
                    "SELECT channel_id, start, stop, title, description FROM programmes"  # noqa: S608
                    f" WHERE channel_id IN ({marks}) AND stop > ? AND start < ?"
                    " ORDER BY channel_id, start"
                )
                rows = self._run(sql, (*chunk, start, end))
                for row in rows:
                    for key in by_id[row[0]]:
                        found.setdefault(key, []).append(Programme(*row))
            return found
        except sqlite3.Error:
            return {}

    def _match(self, name: str, epg_id: str | None = None) -> str | None:
        matcher = self._matcher
        if matcher is None:
            generation = self._generation
            rows = self._run("SELECT id, names FROM channels", ())
            matcher = ChannelMatcher(
                (GuideChannel(i, tuple(n.split("\x1f")) if n else ()) for i, n in rows),
                self._overrides,
            )
            with self._lock:  # a refresh in between makes this one stale: don't keep it
                if generation == self._generation:
                    self._matcher = matcher
        return matcher.match(name, epg_id)

    def _run(self, sql: str, params: tuple[object, ...]) -> list[tuple[Any, ...]]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()
