"""State behind the movie and series detail screens, kept free of widgets for testing.

Detail calls are small (one title), but they can still fail. A failed detail call never
blocks playback: the screen falls back to what the catalogue row already knows.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from iptv_core import AuthError, XtreamClient, XtreamError
from iptv_core.models import Episode, Movie, MovieInfo, Series, SeriesInfo
from iptv_core.redact import redact

log = logging.getLogger(__name__)

REJECTED = "The server no longer accepts this account (it may have expired)."
UNAVAILABLE = "Couldn't load the details. You can still try to play it."


def format_duration(secs: int | None) -> str | None:
    """``6120`` → ``"1 h 42 min"``; under an hour → ``"45 min"``; unknown → ``None``."""
    if not secs or secs <= 0:
        return None
    hours, minutes = divmod(max(round(secs / 60), 1), 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def format_clock(secs: float) -> str:
    """``754`` → ``"12:34"``; an hour or more → ``"1:02:03"``. For resume labels."""
    total = max(int(secs), 0)
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def next_episode(info: SeriesInfo, current: Episode) -> Episode | None:
    """The episode after ``current``: next in its season, else the next season's first.

    Seasons run in order with Specials (season 0) last, and a gap in the numbers is
    skipped. Nothing follows the last episode.
    """
    seasons = sorted(info.season_numbers, key=lambda n: (n == 0, n))
    order = [e for n in seasons for e in info.episodes_in(n)]
    ids = [e.id for e in order]
    if current.id not in ids:
        return None
    index = ids.index(current.id) + 1
    return order[index] if index < len(order) else None


def _facts(*parts: str | None) -> list[str]:
    return [p for p in parts if p]


def _rating(value: float | None) -> str | None:
    return f"★ {value:g}" if value else None


def _year(date: str | None) -> str | None:
    return date[:4] if date and date[:4].isdigit() else None


def _error_message(what: str, exc: XtreamError) -> str:
    if isinstance(exc, AuthError):
        return REJECTED
    log.warning("%s detail failed: %s", what, redact(str(exc)))  # no traceback: URL inside
    return UNAVAILABLE


@dataclass
class MovieDetail:
    client: XtreamClient
    movie: Movie
    info: MovieInfo | None = None
    error: str | None = None

    async def load(self) -> None:
        try:
            self.info = await self.client.vod_info(self.movie.stream_id)
            self.error = None
        except XtreamError as exc:
            self.error = _error_message("Movie", exc)

    @property
    def backdrop(self) -> str | None:
        """Wide artwork for behind the page, when the server has any."""
        return self.info.backdrop if self.info else None

    @property
    def poster(self) -> str | None:
        return (self.info and (self.info.poster or self.info.backdrop)) or self.movie.stream_icon

    @property
    def facts(self) -> list[str]:
        """Year, length, genre and rating, leaving out whatever is unknown."""
        i = self.info
        return _facts(
            _year(i.release_date) if i else None,
            format_duration(i.duration_secs) if i else None,
            i.genre if i else None,
            _rating((i.rating if i else None) or self.movie.rating),
        )

    @property
    def extension(self) -> str:
        """Prefer the detail's container when the catalogue row only had the default."""
        if self.info and self.info.container_extension != "mp4":
            return self.info.container_extension
        return self.movie.container_extension

    def url(self) -> str:
        return self.client.movie_file_url(self.movie.stream_id, self.extension)


@dataclass
class SeriesDetail:
    client: XtreamClient
    series: Series
    info: SeriesInfo | None = None
    season: int | None = None
    error: str | None = None
    seasons: list[int] = field(default_factory=list)

    async def load(self) -> None:
        try:
            self.info = await self.client.series_info(self.series.series_id)
            self.error = None
        except XtreamError as exc:
            self.info, self.seasons, self.season = None, [], None
            self.error = _error_message("Series", exc)
            return
        self.seasons = self.info.season_numbers
        self.season = self.seasons[0] if self.seasons else None
        if not self.seasons:
            self.error = "No episodes are available for this series."

    def select(self, season: int) -> None:
        if season in self.seasons:
            self.season = season

    @property
    def episodes(self) -> list[Episode]:
        if self.info is None or self.season is None:
            return []
        return self.info.episodes_in(self.season)

    @property
    def plot(self) -> str | None:
        return (self.info and self.info.plot) or self.series.plot

    @property
    def backdrop(self) -> str | None:
        """Wide artwork for behind the page, when the server has any."""
        return self.info.backdrop if self.info else None

    @property
    def poster(self) -> str | None:
        return (self.info and (self.info.cover or self.info.backdrop)) or self.series.cover

    @property
    def facts(self) -> list[str]:
        i = self.info
        return _facts(
            _year(i.release_date) if i else None,
            i.genre if i else None,
            _rating((i.rating if i else None) or self.series.rating),
        )

    def season_label(self, number: int) -> str:
        names = {s.season_number: s.name for s in self.info.seasons} if self.info else {}
        return names.get(number) or ("Specials" if number == 0 else f"Season {number}")

    @staticmethod
    def episode_label(episode: Episode) -> str:
        num = f"{episode.episode_num}. " if episode.episode_num is not None else ""
        return f"{num}{episode.title or f'Episode {episode.id}'}"

    def episode_title(self, episode: Episode) -> str:
        """Player title: series name plus the episode."""
        return f"{self.series.name}: {self.episode_label(episode)}"

    def url(self, episode: Episode) -> str:
        return self.client.episode_url(episode.id, episode.container_extension)
