from __future__ import annotations

import httpx
import pytest
import respx

from conftest import load
from iptv_core import AuthError, XtreamClient, XtreamError
from iptv_core.models import Movie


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
