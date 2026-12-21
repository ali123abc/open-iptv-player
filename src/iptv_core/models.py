"""Pydantic models for Xtream Codes API responses.

Providers are inconsistent: IDs and numbers arrive as strings or ints, missing values
as ``""`` or ``null``, and extra keys appear freely. Every model therefore ignores
unknown fields and coerces leniently, so parsing quirks are handled here and nowhere else.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict


def _empty_to_none(value: Any) -> Any:
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


OptStr = Annotated[str | None, BeforeValidator(_empty_to_none)]
OptInt = Annotated[int | None, BeforeValidator(_empty_to_none)]
OptFloat = Annotated[float | None, BeforeValidator(_empty_to_none)]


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
    container_extension: str = "mp4"
    added: OptStr = None


class Series(XtreamModel):
    series_id: int
    name: str
    category_id: OptStr = None
    cover: OptStr = None
    plot: OptStr = None
    rating: OptFloat = None
