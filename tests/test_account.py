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


async def test_active_but_past_expiry(creds: Credentials, api: respx.MockRouter) -> None:
    body = {"user_info": {"auth": 1, "status": "Active", "exp_date": "1700000000"}}
    api.get("/player_api.php").respond(json=body)
    result = await check_account(creds, clock=lambda: 1_800_000_000)
    assert result.info is None and result.error is not None
    assert "expired on 14 Nov 2023" in result.error


async def test_no_expiry_date_means_no_limit(creds: Credentials, api: respx.MockRouter) -> None:
    body = {"user_info": {"auth": 1, "status": "Active", "exp_date": None}}
    api.get("/player_api.php").respond(json=body)
    assert (await check_account(creds)).error is None


async def test_all_in_use_warns_but_signs_in(creds: Credentials, api: respx.MockRouter) -> None:
    user = {"auth": 1, "status": "Active", "max_connections": "1", "active_cons": "1"}
    body = {"user_info": user}
    api.get("/player_api.php").respond(json=body)
    result = await check_account(creds)
    assert result.error is None and result.info is not None  # a warning, not a block
    assert result.notice is not None and "All 1 connection on this account" in result.notice


async def test_free_connection_signs_in(creds: Credentials, api: respx.MockRouter) -> None:
    user = {"auth": 1, "status": "Active", "max_connections": "2", "active_cons": "1"}
    body = {"user_info": user}
    api.get("/player_api.php").respond(json=body)
    result = await check_account(creds)
    assert result.error is None and result.notice is None


async def test_unexpected_response_shape_gives_a_message(
    creds: Credentials, api: respx.MockRouter
) -> None:
    api.get("/player_api.php").respond(json={"user_info": "nope"})
    result = await check_account(creds)
    assert result.error is not None and "Xtream" in result.error


async def test_invalid_url_does_not_escape() -> None:
    bad = Credentials("http://exa mple.invalid", "demo_user", "demo_pass")
    result = await check_account(bad)
    assert result.error is not None


@pytest.mark.parametrize(
    ("user", "blocked"),
    [
        ({"exp_date": "1000"}, True),  # exactly now
        ({"exp_date": "1001"}, False),
        ({"exp_date": "0"}, False),
        ({"exp_date": ""}, False),
        ({"max_connections": "0", "active_cons": "5"}, False),
        ({"max_connections": "2", "active_cons": "5"}, False),
    ],
)
async def test_account_limit_boundaries(
    creds: Credentials, api: respx.MockRouter, user: dict[str, str], blocked: bool
) -> None:
    api.get("/player_api.php").respond(json={"user_info": {"auth": 1, "status": "Active", **user}})
    result = await check_account(creds, clock=lambda: 1000)
    assert (result.error is not None) is blocked


async def test_plural_connection_wording(creds: Credentials, api: respx.MockRouter) -> None:
    user = {"auth": 1, "status": "Active", "max_connections": "2", "active_cons": "2"}
    api.get("/player_api.php").respond(json={"user_info": user})
    result = await check_account(creds)
    assert result.notice is not None and "All 2 connections" in result.notice
