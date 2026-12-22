"""Tests for the fake Xtream server, using the real iptv_core client against it."""

# ruff: noqa: ASYNC210  (short blocking calls to a local in-process server are fine in tests)

from __future__ import annotations

import http.client
from collections.abc import Iterator

import httpx
import pytest
from fake_xtream import DEMO_PASSWORD, DEMO_USER, FakeXtreamServer, Quirks

from iptv_core import Credentials, XtreamClient
from iptv_core.client import AuthError


def creds(server: FakeXtreamServer, password: str = DEMO_PASSWORD) -> Credentials:
    return Credentials(server_url=server.url, username=DEMO_USER, password=password)


@pytest.fixture
def server() -> Iterator[FakeXtreamServer]:
    with FakeXtreamServer() as s:
        yield s


async def test_binds_to_loopback(server: FakeXtreamServer) -> None:
    assert server.url.startswith("http://127.0.0.1:")
    assert server.port > 0


async def test_login_and_catalogue(server: FakeXtreamServer) -> None:
    async with XtreamClient(creds(server)) as c:
        info = await c.account_info()
        assert info.is_authenticated
        assert [x.category_name for x in await c.live_categories()] == [
            "Demo | News",
            "Demo | Sport",
        ]
        assert len(await c.live_streams()) == 3
        assert [m.stream_id for m in await c.live_streams("2")] == [103]
        films = await c.vod_streams("10")
        assert [m.name for m in films] == ["Moonlit Harbour (2024)", "The Quiet Orchard (2023)"]
        detail = await c.vod_info(501)
        assert detail.stream_id == 501
        assert [s.name for s in await c.series("20")] == ["Harbour Lights"]
        seasons = await c.series_info(701)
        assert sorted(seasons.episodes) == [1, 2]


async def test_wrong_password_is_rejected_like_a_real_provider(server: FakeXtreamServer) -> None:
    async with XtreamClient(creds(server, "nope")) as c:
        with pytest.raises(AuthError):
            await c.account_info()


def test_wrong_password_answers_auth_zero_with_http_200(server: FakeXtreamServer) -> None:
    r = httpx.get(f"{server.url}/player_api.php", params={"username": "x", "password": "y"})
    assert r.status_code == 200
    assert r.json() == {"user_info": {"auth": 0}}


async def test_short_epg_and_xmltv(server: FakeXtreamServer) -> None:
    params = {"username": DEMO_USER, "password": DEMO_PASSWORD}
    r = httpx.get(
        f"{server.url}/player_api.php",
        params={**params, "action": "get_short_epg", "stream_id": "101"},
    )
    assert len(r.json()["epg_listings"]) == 2
    x = httpx.get(f"{server.url}/xmltv.php", params=params)
    assert "<title>Demo Bulletin</title>" in x.text


def test_stream_headers_and_range(server: FakeXtreamServer) -> None:
    url = f"{server.url}/movie/{DEMO_USER}/{DEMO_PASSWORD}/501.mp4"
    full = httpx.get(url)
    assert full.status_code == 200
    assert full.headers["cross-origin-resource-policy"] == "cross-origin"
    assert full.headers["accept-ranges"] == "bytes"
    assert 0 < len(full.content) < 1_000_000
    part = httpx.get(url, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206
    assert part.content == full.content[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(full.content)}"
    tail = httpx.get(url, headers={"Range": "bytes=-50"})
    assert tail.content == full.content[-50:]
    assert httpx.get(url, headers={"Range": "bytes=99999999-"}).status_code == 416


def test_stream_needs_the_demo_login(server: FakeXtreamServer) -> None:
    assert httpx.get(f"{server.url}/movie/{DEMO_USER}/wrong/501.mp4").status_code == 403


async def test_empty_first_body_is_retried_by_the_client() -> None:
    with FakeXtreamServer(quirks=Quirks(empty_first=True)) as s:
        async with XtreamClient(creds(s)) as c:
            assert (await c.account_info()).is_authenticated
        assert s.requests.count("/player_api.php") == 2


async def test_redirect_to_a_second_host_is_followed() -> None:
    with FakeXtreamServer(quirks=Quirks(redirect=True)) as s:
        r = httpx.get(
            f"{s.url}/player_api.php",
            params={"username": DEMO_USER, "password": DEMO_PASSWORD},
        )
        assert r.status_code == 302
        assert r.headers["location"].startswith(f"http://localhost:{s.port}/")
        async with XtreamClient(creds(s)) as c:
            assert (await c.account_info()).is_authenticated


def test_second_stream_is_refused_on_a_one_connection_line() -> None:
    with FakeXtreamServer(quirks=Quirks(single_connection=True)) as s:
        s.stream_gate.clear()  # hold the first stream open until the test has asked again
        path = f"/movie/{DEMO_USER}/{DEMO_PASSWORD}/501.mp4"
        first = http.client.HTTPConnection("127.0.0.1", s.port)
        first.request("GET", path)
        resp = first.getresponse()
        resp.read(1024)  # the first stream is open and still sending
        second = httpx.get(f"{s.url}{path}")
        assert second.status_code == 403
        s.stream_gate.set()
        first.close()
