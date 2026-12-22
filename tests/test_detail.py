from __future__ import annotations

import logging

import httpx
import pytest
import respx

from conftest import load
from iptv_app.detail import (
    UNAVAILABLE,
    MovieDetail,
    SeriesDetail,
    format_duration,
    next_episode,
)
from iptv_core import XtreamClient
from iptv_core.models import Episode, Movie, Series, SeriesInfo

MOVIE = Movie(stream_id=501, name="Demo Film (2024)", rating=6.0, container_extension="mkv")
SERIES = Series(series_id=701, name="Demo Drama Series", plot="Catalogue plot.", rating=7.0)


@pytest.mark.parametrize(
    ("secs", "text"),
    [
        (6120, "1 h 42 min"),
        (2700, "45 min"),
        (3600, "1 h 0 min"),
        (20, "1 min"),
        (0, None),
        (None, None),
    ],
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


async def test_movie_rejected_and_fallbacks(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(status_code=401)
    row = MOVIE.model_copy(update={"stream_icon": "http://img.example.invalid/row.jpg"})
    d = MovieDetail(client, row)
    await d.load()
    assert d.error is not None and "expired" in d.error
    assert d.poster == "http://img.example.invalid/row.jpg"
    assert d.url().endswith("/501.mkv")


async def test_missing_fields_hide_cleanly(client: XtreamClient, api: respx.MockRouter) -> None:
    info = {"info": {"releasedate": "TBA", "genre": "", "movie_image": "",
                     "backdrop_path": ["http://img.example.invalid/b.jpg"]},
            "movie_data": {"container_extension": "avi"}}  # fmt: skip
    api.get("/player_api.php").respond(json=info)
    d = MovieDetail(client, Movie(stream_id=1, name="Bare"))
    await d.load()
    assert d.facts == [] and d.poster == "http://img.example.invalid/b.jpg"
    assert d.url().endswith("/1.avi")  # row had only the default


def test_labels_fall_back(client: XtreamClient) -> None:
    d = SeriesDetail(client, SERIES)
    d.info = SeriesInfo.model_validate(
        {"seasons": [{"season_number": 1, "name": "Book One"}], "episodes": {"1": [{"id": 5}]}}
    )
    assert d.season_label(1) == "Book One"
    assert d.episode_label(d.info.episodes_in(1)[0]) == "Episode 5"


def _info(**seasons: list[tuple[int, int | None]]) -> SeriesInfo:
    """Episodes as (id, episode number) for each season, keyed ``s1``, ``s2``..."""
    return SeriesInfo.model_validate(
        {
            "episodes": {
                k[1:]: [{"id": i, "episode_num": n, "season": int(k[1:])} for i, n in eps]
                for k, eps in seasons.items()
            }
        }
    )


def test_next_episode_runs_through_a_season_then_the_next() -> None:
    info = _info(s1=[(12, 2), (11, 1)], s2=[(21, 1)])  # rows can come out of order
    ep = {e.id: e for n in info.season_numbers for e in info.episodes_in(n)}
    assert next_episode(info, ep[11]) == ep[12]
    assert next_episode(info, ep[12]) == ep[21]  # season boundary
    assert next_episode(info, ep[21]) is None  # nothing after the last


def test_next_episode_skips_gaps_and_puts_specials_last() -> None:
    info = _info(s0=[(1, 1)], s1=[(11, 1), (13, 3)], s3=[(31, 1)])  # no episode 2, no season 2
    ep = {e.id: e for n in info.season_numbers for e in info.episodes_in(n)}
    assert next_episode(info, ep[11]) == ep[13]
    assert next_episode(info, ep[13]) == ep[31]
    assert next_episode(info, ep[31]) == ep[1]  # Specials come after the numbered seasons
    assert next_episode(info, ep[1]) is None


def test_next_episode_of_an_unknown_episode_is_none() -> None:
    info = _info(s1=[(11, 1)])
    other = Episode(id=999)
    assert next_episode(info, other) is None
