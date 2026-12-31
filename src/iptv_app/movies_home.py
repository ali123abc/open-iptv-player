"""What the Movies home page shows, kept free of widgets for testing.

Rows come from the local catalogue, a few titles each (CLAUDE.md rule 3). Banner artwork is
not in the film lists: it is one ``get_vod_info`` call per candidate, made in the background,
and only films that come back with wide artwork are kept. Failures are logged and ignored.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Literal

from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamError
from iptv_core.models import Movie, MovieInfo
from iptv_core.redact import redact

log = logging.getLogger(__name__)

Order = Literal["added", "rating"]
ROW_SIZE = 16
GENRE_ROWS = 6
BANNER_CANDIDATES = 10
BANNER_MAX = 5
BANNER_TIMEOUT = 8.0  # seconds for one artwork lookup
LOOKUPS_AT_ONCE = 4
PLOT_LIMIT = 170
OVERFETCH = 4  # ranked lists are filtered by language afterwards


@dataclass
class HomeRow:
    title: str
    movies: list[Movie]
    category_id: str | None = None  # "See all" opens it
    fractions: dict[int, float] = field(default_factory=dict)  # Continue watching bars


@dataclass
class Banner:
    movie: Movie
    backdrop: str
    meta: str
    plot: str


class MoviesHome:
    def __init__(self, browser: VodBrowser) -> None:
        self.browser = browser
        self._banners: list[Banner] | None = None
        self._banners_for: float | None = None

    async def rows(self) -> list[HomeRow]:
        """Continue watching, Recently added, Top rated, then the first genre categories.

        Adult categories are never picked for the page. Continue watching is what the person
        chose to play, so it is shown as it is; the categories stay in the full list.
        """
        b = self.browser
        out: list[HomeRow] = []
        if b.progress is not None and b.recents is not None:
            found = await b.continue_found(b.progress, b.recents)
            movies = [m for m, _ in found if isinstance(m, Movie)]
            if movies:
                ids = {m.stream_id for m in movies}
                fractions = {m.stream_id: p.fraction for m, p in found if m.stream_id in ids}
                out.append(HomeRow("Continue watching", movies, "continue", fractions))
        await b.load_categories()
        ranked_rows: list[tuple[str, Order]] = [
            ("Recently added", "added"),
            ("Top rated", "rating"),
        ]
        for title, order in ranked_rows:
            ranked = await b.catalogue.ranked_movies(
                order, limit=ROW_SIZE * OVERFETCH, exclude_categories=b.adult_categories
            )
            movies = [m for m in b.visible(ranked) if isinstance(m, Movie)][:ROW_SIZE]
            if movies:
                out.append(HomeRow(title, movies))
        genres = [c for c in b.categories if c.category_id not in b.adult_categories]
        for category in genres[:GENRE_ROWS]:
            page = await b.catalogue.items_in_category(
                "movie", category.category_id, limit=ROW_SIZE * 2
            )
            movies = [m for m in b._keep(page) if isinstance(m, Movie)]
            adult = await b.catalogue.movies_listed_in(
                b.adult_categories, [m.stream_id for m in movies]
            )
            movies = [m for m in movies if m.stream_id not in adult][:ROW_SIZE]
            if movies:
                out.append(HomeRow(category.category_name, movies, category.category_id))
        return out

    async def banners(self) -> list[Banner]:
        """Up to five films with wide artwork. Looked up once per catalogue sync."""
        synced = await self.browser.catalogue.synced_at("movie")
        if self._banners is not None and self._banners_for == synced:
            return self._banners
        cat = self.browser.catalogue
        pool: dict[int, Movie] = {}
        orders: list[Order] = ["rating", "added"]
        for order in orders:
            ranked = await cat.ranked_movies(
                order,
                limit=BANNER_CANDIDATES * OVERFETCH,
                exclude_categories=self.browser.adult_categories,
            )
            visible = [m for m in self.browser.visible(ranked) if isinstance(m, Movie)]
            for m in visible[: BANNER_CANDIDATES // 2]:
                pool.setdefault(m.stream_id, m)
        gate = asyncio.Semaphore(LOOKUPS_AT_ONCE)  # some lines throttle parallel calls

        async def one(m: Movie) -> MovieInfo | None:
            async with gate:
                try:
                    return await asyncio.wait_for(self._info(m), BANNER_TIMEOUT)
                except TimeoutError:
                    log.info("Banner artwork lookup timed out")
                    return None

        infos = await asyncio.gather(*(one(m) for m in pool.values()))
        found = [
            Banner(m, info.backdrop, _meta(info), _short(info.plot))
            for m, info in zip(pool.values(), infos, strict=False)
            if info is not None and info.backdrop
        ][:BANNER_MAX]
        if found:  # an empty answer may be a bad moment: try again next time
            self._banners, self._banners_for = found, synced
        return found

    async def _info(self, movie: Movie) -> MovieInfo | None:
        try:
            return await self.browser.client.vod_info(movie.stream_id)
        except XtreamError as exc:  # no traceback: it can chain the URL with credentials
            log.info("No banner artwork for a film: %s", redact(str(exc)))
            return None
        except Exception as exc:
            log.info("No banner artwork for a film: %s", type(exc).__name__)
            return None


def _short(text: str | None) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= PLOT_LIMIT else text[: PLOT_LIMIT - 1].rstrip() + "…"


def _meta(info: MovieInfo) -> str:
    parts: list[str] = []
    if info.genre:
        parts.append(info.genre.split(",")[0].strip())
    if info.release_date and info.release_date[:4].isdigit():
        parts.append(info.release_date[:4])
    if info.duration_secs:
        h, m = divmod(info.duration_secs // 60, 60)
        parts.append(f"{h}h {m:02d}m" if h else f"{m}m")
    if info.rating:
        parts.append(f"★ {info.rating:.1f}")
    return " · ".join(parts)
