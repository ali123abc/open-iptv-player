from __future__ import annotations

import httpx
import pytest
import respx

from conftest import load
from iptv_core import AuthError, Credentials, XtreamClient, XtreamError
from iptv_core.models import Movie, MovieInfo, SeriesInfo


async def test_account_info_parses_string_numbers(
    client: XtreamClient, api: respx.MockRouter, action
) -> None:
    api.get("/player_api.php", params=action(None)).respond(json=load("account_info"))
    info = await client.account_info()
    assert info.is_authenticated
    assert info.user_info.max_connections == 1
    assert info.server_info is not None and info.server_info.https_port is None


async def test_rejected_login_raises_auth_error(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php").respond(json={"user_info": {"auth": 0}})
    with pytest.raises(AuthError):
        await client.account_info()


async def test_live_streams_tolerate_mixed_types(
    client: XtreamClient, api: respx.MockRouter, action
) -> None:
    api.get("/player_api.php", params=action("get_live_streams")).respond(json=load("live_streams"))
    channels = await client.live_streams()
    assert [c.stream_id for c in channels] == [101, 102]
    assert channels[0].stream_icon is None
    assert channels[1].tv_archive_duration == 7


async def test_categories_ids_are_strings(
    client: XtreamClient, api: respx.MockRouter, action
) -> None:
    api.get("/player_api.php", params=action("get_live_categories")).respond(
        json=load("live_categories")
    )
    cats = await client.live_categories()
    assert [c.category_id for c in cats] == ["1", "2"]


async def test_vod_streams_by_category(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php", params={"action": "get_vod_streams", "category_id": "10"}).respond(
        json=load("vod_streams")
    )
    movies = await client.vod_streams("10")
    assert movies[0].container_extension == "mkv"
    assert movies[1].rating is None


async def test_empty_body_is_retried_once(client: XtreamClient, api: respx.MockRouter) -> None:
    route = api.get("/player_api.php").mock(
        side_effect=[httpx.Response(200, content=b""), httpx.Response(200, json=[])]
    )
    assert await client.live_categories() == []
    assert route.call_count == 2


async def test_two_empty_bodies_raise(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(200, content=b"  ")
    with pytest.raises(XtreamError, match="empty"):
        await client.live_categories()


async def test_network_error_message_has_no_credentials(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php").mock(
        side_effect=httpx.ConnectError("boom /live/demo_user/demo_pass/1.ts")
    )
    with pytest.raises(XtreamError) as exc_info:
        await client.live_categories()
    assert "demo_pass" not in str(exc_info.value)


def test_stream_urls(client: XtreamClient) -> None:
    base = "http://xtream.example.invalid:8080"
    assert client.live_url(101) == f"{base}/live/demo_user/demo_pass/101.ts"
    assert client.live_url(101, "m3u8").endswith("/101.m3u8")
    movie = Movie(stream_id=501, name="x", container_extension="mkv")
    assert client.movie_url(movie) == f"{base}/movie/demo_user/demo_pass/501.mkv"
    assert client.episode_url(9, "mp4") == f"{base}/series/demo_user/demo_pass/9.mp4"


async def test_vod_info_flattens_detail(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php", params={"action": "get_vod_info", "vod_id": "501"}).respond(
        json=load("vod_info")
    )
    info = await client.vod_info(501)
    assert info.stream_id == 501
    assert info.name == "Demo Film (2024)"
    assert info.duration_secs == 6120
    assert info.rating == 7.4
    assert info.backdrop == "http://img.example.invalid/backdrops/501.jpg"
    assert info.container_extension == "mkv"
    assert info.cast == "Demo Actor, Another Actor"
    assert info.plot == "A demo film about nothing in particular."
    assert (info.director, info.genre) == ("Demo Director", "Drama")
    assert info.release_date == "2024-03-01"
    assert info.poster == "http://img.example.invalid/posters/501.jpg"


async def test_vod_info_tolerates_empty_info(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php", params={"action": "get_vod_info", "vod_id": "502"}).respond(
        json=load("vod_info_sparse")
    )
    info = await client.vod_info(502)
    assert info.plot is None and info.duration_secs is None and info.backdrop is None
    assert info.container_extension == "mp4"


async def test_vod_info_unknown_id_gives_empty_detail(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php", params={"action": "get_vod_info", "vod_id": "999"}).respond(json=[])
    info = await client.vod_info(999)
    assert info.stream_id == 999
    assert info.name is None and info.container_extension == "mp4"


def test_movie_info_fallback_keys_and_empty_values() -> None:
    info = MovieInfo.model_validate(
        {
            "info": {
                "name": "Fallback Name",
                "description": "Plot via description.",
                "actors": "Demo Actor",
                "release_date": "2020-01-01",
                "cover_big": "http://img.example.invalid/big.jpg",
                "duration_secs": "",
                "rating": None,
                "director": "",
            },
            "movie_data": [],
        }
    )
    assert info.name == "Fallback Name"
    assert info.plot == "Plot via description."
    assert info.cast == "Demo Actor"
    assert info.release_date == "2020-01-01"
    assert info.poster == "http://img.example.invalid/big.jpg"
    assert info.duration_secs is None and info.rating is None and info.director is None


@pytest.mark.parametrize(
    ("raw", "expected"), [("MKV", "mkv"), (None, "mp4"), ("", "mp4"), ("mp4?x=1/../", "mp4")]
)
def test_container_extension_is_url_safe(raw: object, expected: str) -> None:
    movie = Movie.model_validate({"stream_id": 1, "name": "x", "container_extension": raw})
    assert movie.container_extension == expected
    info = MovieInfo.model_validate({"movie_data": {"container_extension": raw}})
    assert info.container_extension == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://img.example.invalid/a.jpg", "http://img.example.invalid/a.jpg"),
        ([], None),
        ("", None),
    ],
)
def test_movie_info_backdrop_shapes(raw: object, expected: str | None) -> None:
    info = MovieInfo.model_validate({"info": {"backdrop_path": raw}, "movie_data": {}})
    assert info.backdrop == expected


async def test_series_info_groups_episodes_by_season(
    client: XtreamClient, api: respx.MockRouter
) -> None:
    api.get("/player_api.php", params={"action": "get_series_info", "series_id": "701"}).respond(
        json=load("series_info")
    )
    info = await client.series_info(701)
    assert info.name == "Demo Drama Series"
    assert info.rating == 8.1
    assert info.backdrop == "http://img.example.invalid/backdrops/701.jpg"
    assert info.director is None
    assert [s.season_number for s in info.seasons] == [1, 2]
    assert info.seasons[0].episode_count == 2 and info.seasons[1].cover is None
    assert info.season_numbers == [1, 2]
    pilot, middle = info.episodes_in(1)
    assert (pilot.id, pilot.episode_num, pilot.title) == (9001, 1, "S1E1 Pilot")
    assert pilot.container_extension == "mp4"
    assert pilot.duration_secs == 2640 and pilot.plot == "The start."
    assert middle.duration_secs is None and middle.image is None
    (s2e1,) = info.episodes_in(2)
    assert (s2e1.season, s2e1.container_extension, s2e1.duration_secs) == (2, "mkv", 2700)
    assert s2e1.plot is None
    assert info.episodes_in(3) == []
    assert client.episode_url(s2e1.id, s2e1.container_extension).endswith(
        "/series/demo_user/demo_pass/9003.mkv"
    )


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"info": [], "seasons": [], "episodes": []},
        {"info": {}, "seasons": None, "episodes": None},
    ],
)
def test_series_info_empty_shapes(body: object) -> None:
    info = SeriesInfo.model_validate(body)
    assert info.name is None and info.seasons == [] and info.episodes == {}
    assert info.season_numbers == []


def test_series_info_episodes_as_list_of_seasons() -> None:
    body = {
        "info": {"name": "Listed"},
        "episodes": [
            [{"id": "1", "season": "1", "episode_num": "1"}],
            [
                {"id": "2", "season": 2, "episode_num": 1},
                {"id": "3", "season": 2, "episode_num": 2},
            ],
        ],
    }
    info = SeriesInfo.model_validate(body)
    assert info.season_numbers == [1, 2]
    assert [e.id for e in info.episodes_in(2)] == [2, 3]
    assert info.seasons == []


def test_series_info_mixed_keys_and_bad_rows() -> None:
    body = {
        "seasons": [{"season_number": ""}, {"name": "no number"}, {"season_number": "1"}],
        "episodes": [
            [
                {"id": "1", "season": "1", "episode_num": ""},
                {"id": "2", "season": 1, "episode_num": "1"},
                {"title": "no id", "season": 1},
                {"id": "", "season": 1},
            ],
            [{"id": "5", "season": "S?"}],
        ],
    }
    info = SeriesInfo.model_validate(body)
    assert [s.season_number for s in info.seasons] == [1]
    assert [e.id for e in info.episodes_in(1)] == [2, 1]  # missing episode_num sorts last
    assert [e.id for e in info.episodes_in(0)] == [5]


def test_series_info_dict_shapes() -> None:
    body = {"episodes": {"": [{"id": 7}], "3": {"0": {"id": 8}, "1": {"id": 9}}}}
    info = SeriesInfo.model_validate(body)
    assert info.season_numbers == [0, 3]
    assert [e.id for e in info.episodes_in(3)] == [8, 9]


@pytest.mark.parametrize(
    ("episodes", "expected"),
    [
        ([{"id": 1, "season": 1}, {"id": 2, "season": "2"}], {1: [1], 2: [2]}),
        ({"1": {"id": 3}}, {1: [3]}),
        ({"1": None, "2": "x"}, {}),
    ],
)
def test_series_info_flat_and_odd_episode_shapes(
    episodes: object, expected: dict[int, list[int]]
) -> None:
    info = SeriesInfo.model_validate({"episodes": episodes})
    assert {n: [e.id for e in eps] for n, eps in info.episodes.items()} == expected


async def test_series_info_rejected_login(client: XtreamClient, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(401)
    with pytest.raises(AuthError):
        await client.series_info(701)


def test_xmltv_url_is_the_accounts_own_guide(client: XtreamClient) -> None:
    assert client.xmltv_url() == (
        "http://xtream.example.invalid:8080/xmltv.php?username=demo_user&password=demo_pass"
    )
    odd = XtreamClient(Credentials("http://xtream.example.invalid", "demo user", "p&ss/1 é"))
    assert odd.xmltv_url().endswith("?username=demo+user&password=p%26ss%2F1+%C3%A9")
