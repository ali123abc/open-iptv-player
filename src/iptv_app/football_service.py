""" "Football now": find channels with a match on air and keep those that are really live.

Rule 6: the guide never blocks anything here, and any failure just shortens the list.
Rule 3: channels are read one category at a time, from the local cache.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from iptv_app.guide_service import Guide
from iptv_core.cache import Catalogue
from iptv_core.epg import Programme
from iptv_core.football import CheckResult, LiveChecker, candidates
from iptv_core.models import LiveChannel

log = logging.getLogger(__name__)

PAGE = 500
NO_FOOTBALL = "No football on air right now."
CHECKING = "Checking which channels are live…"


def checking_note(left: int) -> str:
    return f"{CHECKING} {left} still to check." if left else CHECKING


async def all_live_channels(catalogue: Catalogue) -> list[LiveChannel]:
    """Every live channel, read one category page at a time from the local cache (rule 3)."""
    found: list[LiveChannel] = []
    for cat in await catalogue.categories("live"):
        offset = 0
        while True:
            page = await catalogue.items_in_category(
                "live", cat.category_id, limit=PAGE, offset=offset
            )
            found += [c for c in page if isinstance(c, LiveChannel)]
            if len(page) < PAGE:
                break
            offset += PAGE
    return list({c.stream_id: c for c in found}.values())


@dataclass
class FootballResult:
    channels: list[LiveChannel] = field(default_factory=list)
    unchecked: int = 0
    busy: bool = False
    candidates: int = 0

    def note(self) -> str:
        parts = []
        if self.busy and not self.channels:
            parts.append("Not checked: something is playing or downloading.")
        elif not self.channels:
            parts.append(NO_FOOTBALL)
        if self.unchecked:
            parts.append(
                f"{self.unchecked} possible channels not checked: something started using the line."
            )
        return " ".join(parts)


class FootballNow:
    def __init__(
        self,
        catalogue: Catalogue,
        guide: Callable[[], Guide | None],
        checker: LiveChecker,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._catalogue, self._guide, self._checker, self._clock = catalogue, guide, checker, clock

    async def run(
        self,
        on_live: Callable[[LiveChannel], None] | None = None,
        on_left: Callable[[int], None] | None = None,
    ) -> FootballResult:
        """Check candidates in batches until all are done, or something starts using the line.

        ``on_left`` is told how many candidates are still unchecked after each batch.
        """
        try:
            channels = await self._all_channels()
            at = self._clock()
            now = await self._now_playing(channels)
            cands = candidates(channels, now, at)
            reported: set[int] = set()

            def once(channel: LiveChannel) -> None:
                if channel.stream_id not in reported:
                    reported.add(channel.stream_id)
                    if on_live:
                        on_live(channel)

            while True:  # each batch is capped, so a long list takes several
                checked: CheckResult = await self._checker.check(cands, once)
                if on_left:
                    on_left(checked.unchecked)
                if checked.busy or checked.unchecked == 0:
                    break
        except Exception as exc:  # rule 6; no traceback: it could carry a stream address
            log.warning("Football check failed: %s", type(exc).__name__)
            return FootballResult()
        return FootballResult(checked.live, checked.unchecked, checked.busy, len(cands))

    async def _all_channels(self) -> list[LiveChannel]:
        return await all_live_channels(self._catalogue)

    async def _now_playing(self, channels: list[LiveChannel]) -> dict[str, Programme | None]:
        guide = self._guide()
        if guide is None or not guide.enabled:
            return {}
        ids = {c.name: c.epg_channel_id for c in channels if c.epg_channel_id}
        info = await guide.lookup([c.name for c in channels], ids)
        return {name: n.now for name, n in info.items()}
