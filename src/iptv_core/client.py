"""Async client for the Xtream Codes ``player_api.php`` API.

Known provider behaviour this client handles (measured against a real line):

* The host can be a load balancer that 302s to a delivery node; httpx follows redirects.
* The balancer sometimes answers with an empty body; every API call retries once.
"""

from __future__ import annotations

import logging
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from pydantic import TypeAdapter

from iptv_core.credentials import Credentials
from iptv_core.models import (
    AccountInfo,
    Category,
    LiveChannel,
    Movie,
    MovieInfo,
    Series,
    SeriesInfo,
)
from iptv_core.redact import redact

log = logging.getLogger(__name__)

LiveFormat = Literal["ts", "m3u8"]

_categories = TypeAdapter(list[Category])
_live = TypeAdapter(list[LiveChannel])
_movies = TypeAdapter(list[Movie])
_series = TypeAdapter(list[Series])


class XtreamError(Exception):
    """The server could not be reached or returned something unusable."""


class AuthError(XtreamError):
    """The server rejected the username or password, or the account is not active."""


class XtreamClient:
    def __init__(
        self,
        credentials: Credentials,
        *,
        http: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._creds = credentials
        self._http = http or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        self._owns_http = http is None

    async def __aenter__(self) -> XtreamClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # ---- API calls -------------------------------------------------------------------

    async def account_info(self) -> AccountInfo:
        info = AccountInfo.model_validate(await self._get())
        if not info.is_authenticated:
            raise AuthError("Server rejected the username or password")
        return info

    async def live_categories(self) -> list[Category]:
        return _categories.validate_python(await self._get("get_live_categories"))

    async def live_streams(self, category_id: str | None = None) -> list[LiveChannel]:
        params = {"category_id": category_id} if category_id else {}
        return _live.validate_python(await self._get("get_live_streams", **params))

    async def vod_categories(self) -> list[Category]:
        return _categories.validate_python(await self._get("get_vod_categories"))

    async def vod_streams(self, category_id: str) -> list[Movie]:
        """Movies in one category. Never fetch the full list in the UI: it can be 25 MB."""
        return _movies.validate_python(await self._get("get_vod_streams", category_id=category_id))

    async def vod_info(self, stream_id: int) -> MovieInfo:
        """Detail for one movie: plot, cast, duration and artwork."""
        info = MovieInfo.model_validate(await self._get("get_vod_info", vod_id=str(stream_id)))
        if info.stream_id is None:
            info = info.model_copy(update={"stream_id": stream_id})
        return info

    async def series_categories(self) -> list[Category]:
        return _categories.validate_python(await self._get("get_series_categories"))

    async def series(self, category_id: str) -> list[Series]:
        return _series.validate_python(await self._get("get_series", category_id=category_id))

    async def series_info(self, series_id: int) -> SeriesInfo:
        """Detail for one series, with episodes grouped by season number."""
        return SeriesInfo.model_validate(
            await self._get("get_series_info", series_id=str(series_id))
        )

    # ---- Stream URLs ----------------------------------------------------------------

    def live_url(self, stream_id: int, fmt: LiveFormat = "ts") -> str:
        return self._stream_url("live", stream_id, fmt)

    def movie_url(self, movie: Movie) -> str:
        return self.movie_file_url(movie.stream_id, movie.container_extension)

    def movie_file_url(self, stream_id: int, container_extension: str) -> str:
        return self._stream_url("movie", stream_id, container_extension)

    def episode_url(self, episode_id: int, container_extension: str) -> str:
        return self._stream_url("series", episode_id, container_extension)

    def xmltv_url(self) -> str:
        """The account's own guide address. It holds the login: never log or store it."""
        c = self._creds
        query = urlencode({"username": c.username, "password": c.password})
        return f"{c.server_url}/xmltv.php?{query}"

    def _stream_url(self, kind: str, stream_id: int, ext: str) -> str:
        c = self._creds
        return f"{c.server_url}/{kind}/{c.username}/{c.password}/{stream_id}.{ext}"

    # ---- Transport ------------------------------------------------------------------

    async def _get(self, action: str | None = None, **params: str) -> Any:
        query = {"username": self._creds.username, "password": self._creds.password, **params}
        if action:
            query["action"] = action
        url = f"{self._creds.server_url}/player_api.php"

        for attempt in (1, 2):
            try:
                resp = await self._http.get(url, params=query)
            except httpx.HTTPError as exc:
                raise XtreamError(f"Could not reach server: {redact(str(exc))}") from exc
            if resp.status_code in (401, 403):
                raise AuthError("Server rejected the username or password")
            if resp.status_code >= 400:
                raise XtreamError(f"Server returned HTTP {resp.status_code}")
            if resp.content.strip():
                try:
                    return resp.json()
                except ValueError as exc:
                    raise XtreamError("Server returned a response that is not JSON") from exc
            log.debug("Empty body for action=%s (attempt %d)", action, attempt)
        raise XtreamError("Server returned an empty response twice")
