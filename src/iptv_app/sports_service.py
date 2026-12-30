"""The Sports page's data: football on air now and in the next two days, from the guide.

Rule 6: guide trouble only means an empty page. Rule 3: channels are read a page at a time
from the local cache, and the guide is asked once for all of them.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from iptv_app.football_service import all_live_channels
from iptv_app.guide_service import Guide
from iptv_core.cache import Catalogue
from iptv_core.fixtures import Fixture, Highlight, TeamChannel, highlights, team_channels, upcoming

log = logging.getLogger(__name__)

DAYS_AHEAD = 2
REUSE_FOR = 60.0  # seconds a result is reused when the tab is opened again


@dataclass
class SportsResult:
    fixtures: list[Fixture] = field(default_factory=list)
    highlights: list[Highlight] = field(default_factory=list)
    teams: list[TeamChannel] = field(default_factory=list)
    has_guide: bool = False  # a guide source is set at all


class SportsService:
    def __init__(
        self,
        catalogue: Catalogue,
        guide: Callable[[], Guide | None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._catalogue, self._guide, self._clock = catalogue, guide, clock
        self._last: tuple[float, SportsResult] | None = None

    def forget(self) -> None:
        """Drop the remembered result, e.g. when new guide data arrives."""
        self._last = None

    async def load(self) -> SportsResult:
        now = self._clock()
        if self._last and now - self._last[0] < REUSE_FOR:
            return self._last[1]
        guide = self._guide()
        if guide is None or not guide.enabled:
            return SportsResult()
        try:
            channels = await all_live_channels(self._catalogue)
            ids = {c.name: c.epg_channel_id for c in channels if c.epg_channel_id}
            listings = await guide.window(
                [c.name for c in channels], now, now + DAYS_AHEAD * 86400, ids
            )
            until = now + DAYS_AHEAD * 86400
            fixtures = upcoming(listings, channels, now, until)
            result = SportsResult(
                fixtures,
                highlights(listings, channels, now, until),
                team_channels(channels, fixtures, now),
                True,
            )
        except Exception as exc:  # rule 6
            log.warning("Sports page could not load: %s", type(exc).__name__)
            return SportsResult(has_guide=True)
        if result.fixtures or result.highlights:  # an empty answer may be a failed lookup
            self._last = (now, result)
        return result
