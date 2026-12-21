"""Pydantic models for Xtream Codes API responses.

Providers are inconsistent: IDs and numbers arrive as strings or ints, missing values
as ``""`` or ``null``, and extra keys appear freely. Every model therefore ignores
unknown fields and coerces leniently, so parsing quirks are handled here and nowhere else.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator


def _empty_to_none(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


OptStr = Annotated[str | None, BeforeValidator(_empty_to_none)]
OptInt = Annotated[int | None, BeforeValidator(_empty_to_none)]
OptFloat = Annotated[float | None, BeforeValidator(_empty_to_none)]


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


class Category(XtreamModel):
    category_id: str
    category_name: str
    parent_id: OptInt = None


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
