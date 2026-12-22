from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

from conftest import load
from iptv_core import Credentials, XtreamClient, XtreamError
from iptv_core.cache import CATALOGUE_TTL, Catalogue, SyncProgress, default_path
from iptv_core.models import Category, LiveChannel, Movie, Series


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def cat(tmp_path: Path, clock: FakeClock) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "catalogue.sqlite3", clock=clock)
    yield c
    c.close()


def mock_catalogue(api: respx.MockRouter) -> None:
    live = load("live_streams")

    def route(action: str, **params: str) -> respx.Route:
        return api.get("/player_api.php", params={"action": action, **params})

    route("get_live_categories").respond(json=load("live_categories"))
    route("get_live_streams", category_id="1").respond(json=[live[0]])
    route("get_live_streams", category_id="2").respond(json=[live[1]])
    route("get_vod_categories").respond(json=load("vod_categories"))
    route("get_vod_streams", category_id="10").respond(json=load("vod_streams"))
    route("get_vod_streams", category_id="11").respond(json=load("vod_streams_kids"))
    route("get_series_categories").respond(json=load("series_categories"))
    route("get_series", category_id="20").respond(json=load("series"))


async def test_sync_then_browse(cat: Catalogue, client: XtreamClient, api) -> None:
    mock_catalogue(api)
    await cat.sync(client)

    assert [c.category_name for c in await cat.categories("live")] == ["UK | News", "UK | Sport"]
    news = await cat.items_in_category("live", "1")
    assert news == [LiveChannel(stream_id=101, name="Demo News HD", category_id="1", tv_archive=0)]

    films = await cat.items_in_category("movie", "10")
    assert [m.stream_id for m in films] == [501, 502]
    assert isinstance(films[0], Movie) and films[0].container_extension == "mkv"
    # The same film is listed in two categories, in each category's own order.
    kids = await cat.items_in_category("movie", "11")
    assert [m.stream_id for m in kids] == [503, 501]

    shows = await cat.items_in_category("series", "20")
    assert isinstance(shows[0], Series) and shows[0].rating == 8.1


async def test_paging(cat: Catalogue) -> None:
    movies = [Movie(stream_id=i, name=f"Film {i}") for i in range(10)]
    await cat.store("movie", [Category(category_id="1", category_name="All")], {"1": movies})
    page = await cat.items_in_category("movie", "1", limit=3, offset=6)
    assert [m.stream_id for m in page] == [6, 7, 8]


async def test_search(cat: Catalogue, client: XtreamClient, api) -> None:
    mock_catalogue(api)
    await cat.sync(client)

    names = [i.name for i in await cat.search("demo")]
    assert "Demo News HD" in names and "Demo Drama Series" in names
    assert len(names) == len(set(names)), "an item in two categories is found once"
    assert [i.name for i in await cat.search("dem dra")] == ["Demo Drama Series"]
    assert [i.name for i in await cat.search("cafe")] == ["Café Stories"]
    live = await cat.search("demo", kinds=["live"])
    assert sorted(i.name for i in live) == ["Demo News HD", "Demo Sport 4K"]
    # FTS syntax in user input is treated as plain words.
    assert await cat.search('"') == []
    assert [i.name for i in await cat.search('sport" *')] == ["Demo Sport 4K"]


async def test_staleness(cat: Catalogue, clock: FakeClock) -> None:
    assert await cat.is_stale("live")
    await cat.store("live", [], {})
    assert await cat.synced_at("live") == clock.now
    assert not await cat.is_stale("live")
    clock.now += CATALOGUE_TTL.total_seconds()
    assert await cat.is_stale("live")
    assert await cat.is_stale("movie")


async def test_failed_sync_keeps_old_data(cat: Catalogue, client: XtreamClient, api) -> None:
    mock_catalogue(api)
    await cat.sync(client, kinds=["movie"])

    api.get("/player_api.php", params={"action": "get_vod_streams", "category_id": "11"}).mock(
        side_effect=httpx.ConnectError("down")
    )
    with pytest.raises(XtreamError):
        await cat.sync(client, kinds=["movie"])
    assert len(await cat.items_in_category("movie", "10")) == 2


async def test_resync_replaces_items(cat: Catalogue) -> None:
    one = [Category(category_id="1", category_name="A")]
    await cat.store("movie", one, {"1": [Movie(stream_id=1, name="Old Title")]})
    await cat.store("movie", one, {"1": [Movie(stream_id=2, name="New Title")]})
    assert [m.name for m in await cat.search("title")] == ["New Title"]


async def test_reopen_reads_saved_data(tmp_path: Path) -> None:
    path = tmp_path / "c.sqlite3"
    first = Catalogue(path)
    await first.store("series", [], {"1": [Series(series_id=1, name="Kept")]})
    first.close()
    second = Catalogue(path)
    assert [s.name for s in await second.search("kept")] == ["Kept"]
    second.close()


async def test_search_50k_movies_is_fast(cat: Catalogue) -> None:
    words = ["night", "river", "storm", "garden", "silver", "empire", "ocean", "shadow"]
    cats = [Category(category_id=str(c), category_name=f"Cat {c}") for c in range(100)]
    items = {
        str(c): [
            Movie(stream_id=c * 500 + i, name=f"The {words[i % 8]} {words[c % 8]} {c * 500 + i}")
            for i in range(500)
        ]
        for c in range(100)
    }
    await cat.store("movie", cats, items)

    start = time.perf_counter()
    hits = await cat.search("silver riv", limit=50)
    elapsed = time.perf_counter() - start
    assert len(hits) == 50
    assert elapsed < 0.2, f"search took {elapsed * 1000:.0f} ms"


def test_default_path_per_account(monkeypatch, tmp_path: Path, creds: Credentials) -> None:
    monkeypatch.setattr("iptv_core.cache.user_data_path", lambda *a, **k: tmp_path)
    other = Credentials(creds.server_url, "someone_else", "demo_pass")
    assert default_path(creds) != default_path(other)
    assert "demo_user" not in default_path(creds).name
    assert default_path().name == "catalogue.sqlite3"


async def test_sync_reports_progress_per_category(
    tmp_path: Path, client: XtreamClient, api: respx.MockRouter
) -> None:
    seen: list[SyncProgress] = []

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.params["action"] == "get_vod_categories":
            cats = [{"category_id": "1", "category_name": "A"}]
            return httpx.Response(200, json=[*cats, {"category_id": "2", "category_name": "B"}])
        cid = request.url.params["category_id"]
        movies = [{"stream_id": int(cid) * 10 + n, "name": f"M{n}"} for n in range(3)]
        return httpx.Response(200, json=movies)

    api.get("/player_api.php").mock(side_effect=reply)
    catalogue = Catalogue(tmp_path / "c.sqlite3")
    try:
        await catalogue.sync(client, kinds=["movie"], on_progress=seen.append)
    finally:
        catalogue.close()
    assert seen[0] == SyncProgress("movie", 0, 2, 0)
    assert seen[-1] == SyncProgress("movie", 2, 2, 6)
