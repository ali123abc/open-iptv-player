"""Guide (EPG) for the app: background refresh and now/next lookups that never fail.

Rule 6: guide data must never block browsing or playback. Every failure here is
logged (the message is already redacted by ``GuideStore``) and the UI shows no guide.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from iptv_core.epg import GuideError, Programme
from iptv_core.guide import GUIDE_TTL, GuideStore

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class NowNext:
    now: Programme | None
    next: Programme | None

    def progress(self, at: float) -> float:
        """How far through the current programme ``at`` is, from 0 to 1."""
        if self.now is None or self.now.stop <= self.now.start:
            return 0.0
        return min(1.0, max(0.0, (at - self.now.start) / (self.now.stop - self.now.start)))


def clock_time(at: float) -> str:
    """``at`` as local ``19:00``, or empty when the guide's time is nonsense.

    Windows refuses years past 3000, and one bad row must not stop the others (rule 6).
    """
    try:
        return time.strftime("%H:%M", time.localtime(at))
    except (OSError, OverflowError, ValueError):
        return ""


def guide_line(info: NowNext | None) -> str:
    """One line for the player: ``Now: News · Next 19:00 Weather``; empty without data."""
    if info is None:
        return ""
    parts = []
    if info.now is not None:
        parts.append(f"Now: {info.now.title}")
    if info.next is not None:
        label = f"Next {clock_time(info.next.start)}".rstrip()
        parts.append(f"{label}: {info.next.title}")
    return "  ·  ".join(parts)


class Guide:
    def __init__(self, store: GuideStore, url: str | None, default_url: str | None = None) -> None:
        self.store = store
        self.custom_url = url  # an address the person typed in; kept in the keychain
        self.default_url = default_url  # the account's own xmltv.php, built and never stored

    @property
    def url(self) -> str | None:
        """What to download: the typed-in address, else the account's own guide."""
        return self.custom_url or self.default_url

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    async def refresh_if_stale(self, force: bool = False) -> bool:
        """Download the guide when it is old. Returns whether new data was stored."""
        if not self.url:
            return False
        url = self.url
        try:
            if not force:
                if await asyncio.to_thread(self.store.recently_failed, url):
                    log.info("Guide not asked for again yet: it failed a short while ago")
                    return False
                if not await asyncio.to_thread(self.store.is_stale, GUIDE_TTL, url):
                    return False
            await self.store.refresh(url)
        except GuideError as exc:
            log.warning("Guide update failed: %s", exc)
            return False
        except Exception as exc:  # rule 6: nothing from the guide may escape
            log.warning("Guide update failed: %s", type(exc).__name__)
            return False
        return True

    async def lookup(
        self, names: Iterable[str], epg_ids: Mapping[str, str] | None = None
    ) -> dict[str, NowNext]:
        """Now and next for each channel name; names without a guide entry are left out."""
        url = self.url
        if not url:
            return {}
        wanted = list(dict.fromkeys(names))

        def run() -> dict[str, NowNext]:
            found: dict[str, NowNext] = {}
            if not self.store.matches_source(url):  # another account's or address's guide
                return found
            for name in wanted:
                now, nxt = self.store.now_next(name, epg_id=(epg_ids or {}).get(name))
                if now or nxt:
                    found[name] = NowNext(now, nxt)
            return found

        try:
            return await asyncio.to_thread(run)
        except Exception as exc:  # rule 6
            log.warning("Guide lookup failed: %s", type(exc).__name__)
            return {}

    async def window(
        self,
        names: Iterable[str],
        start: float,
        end: float,
        epg_ids: Mapping[str, str] | None = None,
    ) -> dict[str, list[Programme]]:
        """Programmes in ``[start, end)`` per channel name; empty on any failure (rule 6)."""
        url = self.url
        if not url:
            return {}
        wanted = list(dict.fromkeys(names))

        def run() -> dict[str, list[Programme]]:
            if not self.store.matches_source(url):
                return {}
            return self.store.window(wanted, start, end, epg_ids)

        try:
            return await asyncio.to_thread(run)
        except Exception as exc:
            log.warning("Guide window lookup failed: %s", type(exc).__name__)
            return {}

    async def window_of(
        self,
        channels: Iterable[tuple[int | str, str, str | None]],
        start: float,
        end: float,
    ) -> dict[int | str, list[Programme]]:
        """Like ``window`` but keyed by the caller's key (the stream id), one match per channel."""
        url = self.url
        if not url:
            return {}
        wanted = list(channels)

        def run() -> dict[int | str, list[Programme]]:
            if not self.store.matches_source(url):
                return {}
            return self.store.window_of(wanted, start, end)

        try:
            return await asyncio.to_thread(run)
        except Exception as exc:
            log.warning("Guide window lookup failed: %s", type(exc).__name__)
            return {}


async def show_now_next(
    guide: Guide,
    name: str,
    still_showing: Callable[[], bool],
    show: Callable[[str], None],
    epg_id: str | None = None,
) -> None:
    """Look up ``name`` and ``show`` its now/next line, unless the player has moved on."""
    found = await guide.lookup([name], {name: epg_id} if epg_id else None)
    if still_showing():
        show(guide_line(found.get(name)))
