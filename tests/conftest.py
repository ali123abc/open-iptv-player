"""Shared fixtures. Uses ONLY fake data: never put real provider URLs or credentials here."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import respx

from iptv_core import Credentials, XtreamClient

FIXTURES = Path(__file__).parent / "fixtures"
SERVER = "http://xtream.example.invalid:8080"


def load(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def creds() -> Credentials:
    return Credentials(server_url=SERVER + "/", username="demo_user", password="demo_pass")


@pytest.fixture
def api() -> respx.MockRouter:
    with respx.mock(base_url=SERVER, assert_all_called=False) as router:
        yield router


@pytest.fixture
async def client(creds: Credentials, api: respx.MockRouter) -> AsyncIterator[XtreamClient]:
    async with XtreamClient(creds) as c:
        yield c


@pytest.fixture
def action() -> Callable[[str | None], dict[str, str]]:
    def _params(name: str | None) -> dict[str, str]:
        p = {"username": "demo_user", "password": "demo_pass"}
        if name:
            p["action"] = name
        return p

    return _params
