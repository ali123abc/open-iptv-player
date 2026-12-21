from __future__ import annotations

import httpx
import pytest
import respx

from conftest import load
from iptv_app.account import check_account, is_plain_http, normalise_server_url
from iptv_core import Credentials


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("xtream.example.invalid:8080", "http://xtream.example.invalid:8080"),
        (" https://xtream.example.invalid/ ", "https://xtream.example.invalid"),
        ("", ""),
    ],
)
def test_normalise_server_url(typed: str, expected: str) -> None:
    assert normalise_server_url(typed) == expected


def test_plain_http_detection() -> None:
    assert is_plain_http("http://xtream.example.invalid")
    assert not is_plain_http("https://xtream.example.invalid")


async def test_good_account(creds: Credentials, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json=load("account_info"))
    result = await check_account(creds)
    assert result.error is None and result.info is not None


async def test_rejected_password(creds: Credentials, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json={"user_info": {"auth": 0}})
    result = await check_account(creds)
    assert result.error is not None and "password" in result.error


async def test_unreachable_server(creds: Credentials, api: respx.MockRouter) -> None:
    api.get("/player_api.php").mock(side_effect=httpx.ConnectError("refused"))
    result = await check_account(creds)
    assert result.error is not None and "reach" in result.error


async def test_expired_account(creds: Credentials, api: respx.MockRouter) -> None:
    api.get("/player_api.php").respond(json={"user_info": {"auth": 1, "status": "Expired"}})
    result = await check_account(creds)
    assert result.error is not None and "Expired" in result.error


@pytest.mark.parametrize(
    "creds",
    [
        Credentials("", "demo_user", "demo_pass"),
        Credentials("http://xtream.example.invalid", "demo_user", ""),
        Credentials("ftp://xtream.example.invalid", "demo_user", "demo_pass"),
    ],
)
async def test_bad_input_is_caught_before_any_request(creds: Credentials) -> None:
    with respx.mock(assert_all_called=False) as router:
        result = await check_account(creds)
        assert result.error is not None
        assert not router.calls
