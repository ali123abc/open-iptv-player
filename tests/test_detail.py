from __future__ import annotations

import logging

import httpx
import pytest
import respx

from conftest import load
from iptv_app.detail import UNAVAILABLE, MovieDetail, SeriesDetail, format_duration
from iptv_core import XtreamClient
from iptv_core.models import Movie, Series

MOVIE = Movie(stream_id=501, name="Demo Film (2024)", rating=6.0, container_extension="mkv")
SERIES = Series(series_id=701, name="Demo Drama Series", plot="Catalogue plot.", rating=7.0)


@pytest.mark.parametrize(
    ("secs", "text"),
    [(6120, "1 h 42 min"), (2700, "45 min"), (3600, "1 h 0 min"), (0, None), (None, None)],
)
def test_format_duration(secs: int | None, text: str | None) -> None:
    assert format_duration(secs) == text


async def test_movie_detail(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php", params={"action": "get_vod_info"}).respond(json=load("vod_info"))
    d = MovieDetail(client, MOVIE)
    await d.load()
    assert d.error is None
    assert d.facts == ["2024", "1 h 42 min", "Drama", "★ 7.4"]
    assert d.poster == "http://img.example.invalid/posters/501.jpg"
    assert d.url().endswith("/movie/demo_user/demo_pass/501.mkv")


async def test_movie_detail_failure_still_playable(
    client: XtreamClient, api: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    api.get("/player_api.php").mock(
        side_effect=httpx.ConnectError("boom ?username=demo_user&password=demo_pass")
    )
    d = MovieDetail(client, MOVIE)
    with caplog.at_level(logging.WARNING):
        await d.load()
    assert d.error == UNAVAILABLE and d.facts == ["★ 6"]
    assert "demo_pass" not in caplog.text and all(r.exc_info is None for r in caplog.records)
    assert d.url().endswith("/501.mkv")


async def test_rejected_account(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(status_code=401)
    d = SeriesDetail(client, SERIES)
    await d.load()
    assert d.error is not None and "expired" in d.error and d.episodes == []


async def test_series_detail_seasons_and_episodes(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php", params={"action": "get_series_info"}).respond(
        json=load("series_info")
    )
    d = SeriesDetail(client, SERIES)
    await d.load()
    assert d.seasons == [1, 2] and d.season == 1
    assert [d.episode_label(e) for e in d.episodes] == ["1. S1E1 Pilot", "2. S1E2 Middle"]
    assert d.season_label(1) == "Season 1" and d.season_label(0) == "Specials"
    assert d.facts == ["2023", "Drama", "★ 8.1"]
    assert d.plot == "A demo."
    d.select(2)
    (ep,) = d.episodes
    assert d.url(ep).endswith("/series/demo_user/demo_pass/9003.mkv")
    assert d.episode_title(ep) == "Demo Drama Series: 1. S2E1 Return"
    d.select(9)
    assert d.season == 2


async def test_series_without_episodes(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json=[])
    d = SeriesDetail(client, SERIES)
    await d.load()
    assert d.seasons == [] and d.season is None and d.episodes == []
    assert d.error == "No episodes are available for this series."
    assert d.plot == "Catalogue plot." and d.facts == ["★ 7"]
