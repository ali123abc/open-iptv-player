from __future__ import annotations

import logging
import tomllib
from pathlib import Path

import httpx
import pytest
import respx

from conftest import load
from iptv_core import updates
from iptv_core.settings import Settings
from iptv_core.updates import (
    LATEST_URL,
    Release,
    check,
    due,
    has_build_for,
    newer_release,
    parse_version,
)
from iptv_core.version import __version__


def test_parse_version() -> None:
    assert parse_version("open-iptv-player-v1.2.3") == (1, 2, 3)
    assert parse_version("0.10.0") == (0, 10, 0)
    assert parse_version("nightly") is None
    assert parse_version("") is None
    assert parse_version(__version__) is not None  # the installed version is readable


def test_due_once_a_day() -> None:
    day = updates.CHECK_EVERY.total_seconds()
    assert due(0.0, 100_000.0)  # never checked
    assert not due(1_000.0, 1_000.0 + day - 1)
    assert due(1_000.0, 1_000.0 + day)


@respx.mock
async def test_newer_release_is_reported() -> None:
    respx.get(LATEST_URL).respond(json=load("github_release_latest"))
    found = await newer_release("0.2.0")
    assert found == Release(
        "1.0.0",
        "https://github.com/ali123abc/open-iptv-player/releases/tag/open-iptv-player-v1.0.0",
    )


@respx.mock
async def test_same_or_older_is_not() -> None:
    respx.get(LATEST_URL).respond(json=load("github_release_latest"))
    assert await newer_release("1.0.0") is None
    assert await newer_release("1.10.0") is None  # compared as numbers, not text


@respx.mock
async def test_odd_answers_are_ignored() -> None:
    route = respx.get(LATEST_URL)
    route.respond(json={"tag_name": "v2.0.0", "html_url": "https://evil.example.invalid/x"})
    assert await newer_release("0.2.0") is None  # never link off GitHub
    route.respond(json={"tag_name": "v2.0.0", "html_url": "https://github.com/someone/else"})
    assert await newer_release("0.2.0") is None  # nor to another project
    route.respond(content=b"<html>busy</html>")
    assert await newer_release("0.2.0") is None
    route.respond(json={"tag_name": None})
    assert await newer_release("0.2.0") is None
    route.respond(json=["not", "an", "object"])
    assert await newer_release("0.2.0") is None
    route.respond(content=b"")
    assert await newer_release("0.2.0") is None
    for status in (403, 404, 502):  # rate limit, no releases yet, GitHub trouble
        route.respond(status_code=status, json={"message": "nope"})
        assert await newer_release("0.2.0") is None


@respx.mock
async def test_offline_is_quiet(caplog: pytest.LogCaptureFixture) -> None:
    respx.get(LATEST_URL).mock(side_effect=httpx.ConnectError("no network"))
    with caplog.at_level(logging.INFO):
        assert await newer_release("0.2.0") is None
    assert "Update check skipped: ConnectError" in caplog.text


def test_version_module_matches_pyproject() -> None:
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))
    assert __version__ == project["project"]["version"]


@respx.mock
async def test_check_once_a_day_and_once_per_version() -> None:
    route = respx.get(LATEST_URL).respond(json=load("github_release_latest"))
    settings = Settings()
    day = updates.CHECK_EVERY.total_seconds()
    found = await check(settings, 100_000.0, "0.2.0")
    assert found is not None and found.version == "1.0.0"
    assert settings.notified_version == "1.0.0" and settings.update_checked_at == 100_000.0
    assert await check(settings, 100_000.0 + 60, "0.2.0") is None  # not due: no request
    assert route.call_count == 1
    assert await check(settings, 100_000.0 + day, "0.2.0") is None  # already announced
    assert route.call_count == 2 and settings.update_checked_at == 100_000.0 + day
    settings.check_updates = False
    assert await check(settings, 100_000.0 + 3 * day, "0.2.0") is None
    assert route.call_count == 2  # turned off: no request at all


@respx.mock
async def test_a_given_client_is_left_open() -> None:
    respx.get(LATEST_URL).respond(json=load("github_release_latest"))
    async with httpx.AsyncClient() as http:
        assert await newer_release("0.2.0", http) is not None
        assert not http.is_closed


def test_has_build_for_platform() -> None:
    windows_only = ["Open-IPTV-Player-1.0.0-windows-setup.exe"]
    assert has_build_for(windows_only, "win32")
    assert not has_build_for(windows_only, "darwin")  # Mac paused: no Mac notice
    assert has_build_for(["Open-IPTV-Player-0.3.0-macos.dmg"], "darwin")
    assert has_build_for([], "darwin")  # no file list: announce
    assert has_build_for(windows_only, "linux")


@respx.mock
async def test_mac_not_told_about_windows_only_release() -> None:
    data = load("github_release_latest")
    data["assets"] = [{"name": "Open-IPTV-Player-1.0.0-windows-setup.exe"}]
    respx.get(LATEST_URL).respond(json=data)
    assert await newer_release("0.3.0", platform="darwin") is None
    assert await newer_release("0.3.0", platform="win32") is not None
