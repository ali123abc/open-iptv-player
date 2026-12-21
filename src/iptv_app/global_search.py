"""One search box across Live TV, Movies and Series, kept free of widgets for testing.

Searches only the local catalogue cache (rule 3), a few results per kind. Movies and
series go through each kind's language filter, as their own screens do.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.filters import CatalogueFilter
from iptv_core.models import LiveChannel, Movie, Series

PER_KIND = 30


@dataclass
class Results:
    live: list[LiveChannel] = field(default_factory=list)
    movies: list[Movie] = field(default_factory=list)
    series: list[Series] = field(default_factory=list)
    not_downloaded: list[str] = field(default_factory=list)  # e.g. ["Movies"]

    def empty(self) -> bool:
        return not (self.live or self.movies or self.series)


class GlobalSearch:
    def __init__(
        self, catalogue: Catalogue, client: XtreamClient, language: CatalogueFilter
    ) -> None:
        self.catalogue = catalogue
        self._movies = VodBrowser(catalogue, client, "movie", language)
        self._series = VodBrowser(catalogue, client, "series", language)

    async def run(self, text: str) -> Results:
        if not text.strip():
            return Results()
        hits = await self.catalogue.search(text, kinds=["live"], limit=PER_KIND)
        for browser in (self._movies, self._series):
            await browser.load_categories()  # cheap; picks up a sync on their screens
            await browser.search(text)
        missing = [
            name
            for kind, name in (("live", "Live TV"), ("movie", "Movies"), ("series", "Series"))
            if await self.catalogue.synced_at(kind) is None
        ]
        return Results(
            not_downloaded=missing,
            live=[c for c in hits if isinstance(c, LiveChannel)],
            movies=[m for m in self._movies.items if isinstance(m, Movie)][:PER_KIND],
            series=[s for s in self._series.items if isinstance(s, Series)][:PER_KIND],
        )
