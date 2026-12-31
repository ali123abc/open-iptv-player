"""Pydantic models for Xtream Codes API responses.

Providers are inconsistent: IDs and numbers arrive as strings or ints, missing values
as ``""`` or ``null``, and extra keys appear freely. Every model therefore ignores
unknown fields and coerces leniently, so parsing quirks are handled here and nowhere else.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator


def _empty_to_none(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


OptStr = Annotated[str | None, BeforeValidator(_empty_to_none)]


def _to_float(value: Any) -> float | None:
    """A finite number from an int, float or numeric string; ``None`` for anything else.

    Optional numbers are nice-to-have metadata, so ``"N/A"`` or ``"45:00"`` must not
    fail a whole page. Required IDs stay strict: they are needed to play.
    """
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _opt_int(value: Any) -> int | None:
    number = _to_float(value)
    return None if number is None else int(number)


OptInt = Annotated[int | None, BeforeValidator(_opt_int)]
OptFloat = Annotated[float | None, BeforeValidator(_to_float)]


def _extension(value: Any) -> Any:
    """Container extensions go into stream URL paths: accept short alphanumerics only."""
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9]{1,8}", value.strip()):
        return value.strip().lower()
    return "mp4"


Extension = Annotated[str, BeforeValidator(_extension)]


class XtreamModel(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True, frozen=True)


class UserInfo(XtreamModel):
    auth: int = 0
    status: OptStr = None
    exp_date: OptInt = None
    max_connections: OptInt = None
    active_cons: OptInt = None


class ServerInfo(XtreamModel):
    url: OptStr = None
    port: OptStr = None
    https_port: OptStr = None
    server_protocol: OptStr = None
    timezone: OptStr = None


class AccountInfo(XtreamModel):
    user_info: UserInfo
    server_info: ServerInfo | None = None

    @property
    def is_authenticated(self) -> bool:
        return self.user_info.auth == 1


def _flag(value: Any) -> bool:
    """``is_adult`` arrives as 0/1, "0"/"1", a bool, or not at all."""
    return str(value).strip().lower() in ("1", "true", "yes")


class Category(XtreamModel):
    category_id: str
    category_name: str
    parent_id: OptInt = None
    is_adult: Annotated[bool, BeforeValidator(_flag)] = False  # the provider's own marker


class LiveChannel(XtreamModel):
    stream_id: int
    name: str
    category_id: OptStr = None
    stream_icon: OptStr = None
    epg_channel_id: OptStr = None
    tv_archive: OptInt = None
    tv_archive_duration: OptInt = None


class Movie(XtreamModel):
    stream_id: int
    name: str
    category_id: OptStr = None
    stream_icon: OptStr = None
    rating: OptFloat = None
    container_extension: Extension = "mp4"
    added: OptStr = None


class Series(XtreamModel):
    series_id: int
    name: str
    category_id: OptStr = None
    cover: OptStr = None
    plot: OptStr = None
    rating: OptFloat = None


def _first_or_none(value: Any) -> Any:
    """``backdrop_path`` arrives as a list of URLs, a single string, or nothing."""
    if isinstance(value, list):
        value = value[0] if value else None
    return _empty_to_none(value)


def _dict_or_empty(value: Any) -> dict[str, Any]:
    """Providers send ``[]`` instead of ``{}`` for an empty object."""
    return value if isinstance(value, dict) else {}


class MovieInfo(XtreamModel):
    """One movie's detail page, flattened from ``get_vod_info``'s ``info`` and ``movie_data``."""

    stream_id: OptInt = None
    name: OptStr = None
    plot: OptStr = None
    cast: OptStr = None
    director: OptStr = None
    genre: OptStr = None
    release_date: OptStr = None
    duration_secs: OptInt = None
    poster: OptStr = None
    backdrop: Annotated[str | None, BeforeValidator(_first_or_none)] = None
    rating: OptFloat = None
    container_extension: Extension = "mp4"

    @model_validator(mode="before")
    @classmethod
    def _flatten(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}  # some panels answer [] for an unknown id
        if "info" not in data and "movie_data" not in data:
            return data
        info = _dict_or_empty(data.get("info"))
        movie = _dict_or_empty(data.get("movie_data"))
        flat: dict[str, Any] = {
            "stream_id": movie.get("stream_id"),
            "name": movie.get("name") or info.get("name"),
            "plot": info.get("plot") or info.get("description"),
            "cast": info.get("cast") or info.get("actors"),
            "director": info.get("director"),
            "genre": info.get("genre"),
            "release_date": info.get("releasedate") or info.get("release_date"),
            "duration_secs": info.get("duration_secs"),
            "poster": info.get("movie_image") or info.get("cover_big"),
            "backdrop": info.get("backdrop_path"),
            "rating": info.get("rating"),
        }
        if movie.get("container_extension") is not None:
            flat["container_extension"] = movie["container_extension"]
        return flat


class Episode(XtreamModel):
    id: int
    title: OptStr = None
    season: OptInt = None
    episode_num: OptInt = None
    container_extension: Extension = "mp4"
    duration_secs: OptInt = None
    plot: OptStr = None
    image: OptStr = None

    @model_validator(mode="before")
    @classmethod
    def _lift_info(cls, data: Any) -> Any:
        """Duration, plot and still image sit in a nested ``info`` object (or ``[]``)."""
        if not isinstance(data, dict):
            return data
        info = _dict_or_empty(data.get("info"))
        return {
            **data,
            "season": _as_int(data.get("season"), None),
            "episode_num": _as_int(data.get("episode_num"), None),
            "duration_secs": info.get("duration_secs"),
            "plot": info.get("plot"),
            "image": info.get("movie_image"),
        }


class Season(XtreamModel):
    season_number: int
    name: OptStr = None
    episode_count: OptInt = None
    cover: OptStr = None
    overview: OptStr = None
    air_date: OptStr = None


def _as_int(value: Any, default: int | None = 0) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _rows(value: Any) -> list[Any]:
    """A season's episodes: a list, a dict of rows keyed by position, or one row."""
    if isinstance(value, dict):
        return [value] if "id" in value else list(value.values())
    return value if isinstance(value, list) else [value]


def _episodes_by_season(value: Any) -> Any:
    """Group episodes by season number, whatever shape the panel sends.

    Seen shapes: ``{"1": [...]}``, a list of per-season lists, and ``[]`` for none.
    Season keys may be strings or ints; unparseable ones go to season 0. Rows without
    an episode id cannot be played, so they are dropped rather than failing the series.
    """
    if isinstance(value, dict):
        groups = [(_as_int(k), _rows(v)) for k, v in value.items()]
    elif isinstance(value, list):
        groups = [(None, _rows(item)) for item in value]
    else:
        return {}
    grouped: dict[int, list[Any]] = {}
    for key, rows in groups:
        for row in rows:
            if not isinstance(row, dict) or _as_int(row.get("id"), None) is None:
                continue
            season = key if key is not None else _as_int(row.get("season"))
            grouped.setdefault(season or 0, []).append(row)
    return grouped


class SeriesInfo(XtreamModel):
    """A series' detail page from ``get_series_info``: info, seasons and episodes."""

    name: OptStr = None
    plot: OptStr = None
    cast: OptStr = None
    director: OptStr = None
    genre: OptStr = None
    release_date: OptStr = None
    rating: OptFloat = None
    cover: OptStr = None
    backdrop: Annotated[str | None, BeforeValidator(_first_or_none)] = None
    seasons: list[Season] = []
    episodes: Annotated[dict[int, list[Episode]], BeforeValidator(_episodes_by_season)] = {}

    @model_validator(mode="before")
    @classmethod
    def _flatten(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return {}  # unknown ids can come back as []
        info = _dict_or_empty(data.get("info"))
        seasons = data.get("seasons")
        return {
            "name": info.get("name"),
            "plot": info.get("plot"),
            "cast": info.get("cast"),
            "director": info.get("director"),
            "genre": info.get("genre"),
            "release_date": info.get("releaseDate") or info.get("release_date"),
            "rating": info.get("rating"),
            "cover": info.get("cover"),
            "backdrop": info.get("backdrop_path"),
            "seasons": [
                s
                for s in (seasons if isinstance(seasons, list) else [])
                if isinstance(s, dict) and _as_int(s.get("season_number"), None) is not None
            ],
            "episodes": data.get("episodes"),
        }

    @property
    def season_numbers(self) -> list[int]:
        """Seasons that actually have episodes, in order (the seasons list can be empty)."""
        return sorted(n for n, eps in self.episodes.items() if eps)

    def episodes_in(self, season: int) -> list[Episode]:
        """One season's episodes in episode order."""
        eps = self.episodes.get(season, [])
        return sorted(eps, key=lambda e: (e.episode_num is None, e.episode_num or 0))
