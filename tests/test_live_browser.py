from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from conftest import load
from iptv_app import live_browser
from iptv_app.live_browser import LiveBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.models import Category, LiveChannel


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


def mock_live(api: respx.MockRouter) -> None:
    live = load("live_streams")
    api.get("/player_api.php", params={"action": "get_live_categories"}).respond(
        json=load("live_categories")
    )
    for i, ch in enumerate(live, start=1):
        api.get(
            "/player_api.php", params={"action": "get_live_streams", "category_id": str(i)}
        ).respond(json=[ch])


async def test_first_open_syncs_and_browses(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    assert await b.refresh_if_stale() is None
    assert [c.category_id for c in b.categories] == ["1", "2"]
    await b.open_category("2")
    assert [c.name for c in b.channels] == ["Demo Sport 4K"]
    await b.search("news")
    assert [c.name for c in b.channels] == ["Demo News HD"]
    await b.search("  ")
    assert [c.name for c in b.channels] == ["Demo Sport 4K"]


async def test_fresh_cache_is_not_refetched(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    await b.refresh_if_stale()
    calls = len(api.calls)
    await b.refresh_if_stale()
    assert len(api.calls) == calls


async def test_failed_sync_keeps_saved_channels(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter
) -> None:
    mock_live(api)
    b = LiveBrowser(cat, client)
    await b.refresh_if_stale()
    api.clear()
    api.get("/player_api.php").mock(side_effect=httpx.ConnectError("down"))
    error = await b.refresh_if_stale(force=True)
    assert error is not None and "saved list" in error
    await b.load_categories()
    assert len(b.categories) == 2


async def test_paging(cat: Catalogue, client: XtreamClient, monkeypatch) -> None:
    monkeypatch.setattr(live_browser, "PAGE_SIZE", 4)
    chans = [LiveChannel(stream_id=i, name=f"Channel {i}") for i in range(10)]
    await cat.store("live", [Category(category_id="1", category_name="All")], {"1": chans})
    b = LiveBrowser(cat, client)
    await b.open_category("1")
    assert len(b.channels) == 4 and b.has_more
    await b.load_more()
    await b.load_more()
    assert [c.stream_id for c in b.channels] == list(range(10)) and not b.has_more


@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_account_gets_its_own_message(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, status: int
) -> None:
    api.get("/player_api.php").respond(status_code=status)
    error = await LiveBrowser(cat, client).refresh_if_stale()
    assert error is not None and "expired" in error


async def test_sync_failure_log_has_no_credentials(
    cat: Catalogue, client: XtreamClient, api: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    api.get("/player_api.php").mock(
        side_effect=httpx.ConnectError("boom ?username=demo_user&password=demo_pass")
    )
    with caplog.at_level(logging.WARNING):
        await LiveBrowser(cat, client).refresh_if_stale()
    assert caplog.records and "demo_pass" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)
