from __future__ import annotations

import asyncio
import gzip
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from iptv_core.epg import GuideError
from iptv_core.guide import GUIDE_TTL, GuideStore

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T18 = datetime(2026, 12, 21, 18, tzinfo=UTC).timestamp()


class Clock:
    now = T18 + 1800  # 18:30, during the evening bulletin

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> Iterator[GuideStore]:
    s = GuideStore(tmp_path / "guide.sqlite3", clock=clock, overrides={"Odd": "demo-sport"})
    yield s
    s.close()


async def test_refresh_then_now_next(store: GuideStore, clock: Clock) -> None:
    with respx.mock:
        respx.get(URL).respond(content=gzip.compress(GUIDE))
        assert store.is_stale()
        await store.refresh(URL)
    assert not store.is_stale()
    now, nxt = store.now_next("UK | Demo News HD")
    assert now is not None and now.title == "Evening Demo Bulletin"
    assert nxt is not None and nxt.title == "Demo Weather"
    assert [p and p.title for p in store.now_next("Odd")] == [None, "Demo Match"]
    assert store.now_next("Unknown") == (None, None)  # also what an empty store gives
    clock.now += GUIDE_TTL.total_seconds()
    assert store.is_stale()


async def test_old_programmes_are_dropped(store: GuideStore, clock: Clock) -> None:
    clock.now = T18 + 6 * 3600  # 00:00: the 18:00 bulletin ended over two hours ago
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    assert store.now_next("Demo News", at=T18 + 60) == (None, None)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(503),
        httpx.Response(200, content=b""),  # empty twice
        httpx.Response(200, content=b"<tv><programme"),
        httpx.ConnectError("refused ?username=demo_user&password=demo_pass"),
    ],
)
async def test_failures_raise_guide_error_and_keep_old_guide(
    store: GuideStore, response: httpx.Response | Exception
) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
        respx.get(URL).mock(
            side_effect=[response] if isinstance(response, Exception) else None,
            return_value=response if isinstance(response, httpx.Response) else None,
        )
        with pytest.raises(GuideError) as err:
            await store.refresh(URL)
    assert "demo_pass" not in str(err.value)
    assert store.now_next("Demo News")[0] is not None


async def test_url_is_never_stored(store: GuideStore, tmp_path: Path) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    store.close()
    raw = (tmp_path / "guide.sqlite3").read_bytes()
    assert b"demo_pass" not in raw and b"demo_user" not in raw


async def test_empty_body_is_retried_once(store: GuideStore) -> None:
    with respx.mock:
        respx.get(URL).mock(side_effect=[httpx.Response(200), httpx.Response(200, content=GUIDE)])
        await store.refresh(URL)
    assert store.now_next("Demo News")[0] is not None


async def test_matcher_follows_a_new_guide(store: GuideStore) -> None:
    renamed = GUIDE.replace(b"Demo News<", b"Other Name<").replace(b"Demo News +1", b"x")
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
        assert store.now_next("Demo News")[0] is not None
        respx.get(URL).respond(content=renamed)
        await store.refresh(URL)
    assert store.now_next("Other Name")[0] is not None


async def test_bad_url_raises_guide_error(store: GuideStore) -> None:
    with pytest.raises(GuideError) as err:
        await store.refresh(
            "https://guide.example.invalid/\x00?username=demo_user&password=demo_pass"
        )
    assert "demo_pass" not in str(err.value)


async def _loaded(store: GuideStore) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)


async def test_window_groups_programmes_per_channel(store: GuideStore) -> None:
    await _loaded(store)
    got = store.window(["UK | Demo News HD", "Odd", "Unknown"], T18, T18 + 2 * 3600)
    assert list(got) == ["UK | Demo News HD", "Odd"]  # unmatched names are left out
    assert [p.title for p in got["UK | Demo News HD"]] == ["Evening Demo Bulletin", "Demo Weather"]
    assert [p.title for p in got["Odd"]] == ["Demo Match"]


async def test_window_edges_overlap_but_do_not_touch(store: GuideStore) -> None:
    await _loaded(store)
    bulletin_end, weather_end = T18 + 3600, T18 + 5400
    titles = lambda a, b: [p.title for p in store.window(["Demo News"], a, b).get("Demo News", [])]  # noqa: E731
    assert titles(bulletin_end - 1, bulletin_end + 1) == ["Evening Demo Bulletin", "Demo Weather"]
    assert titles(bulletin_end, weather_end) == ["Demo Weather"]  # stop == start: no overlap
    assert titles(T18 - 600, T18) == []  # window ends exactly at the first start
    assert titles(weather_end, weather_end + 3600) == []


async def test_window_bad_input_and_empty_store(store: GuideStore) -> None:
    assert store.window(["Demo News"], T18, T18 + 3600) == {}  # empty store
    await _loaded(store)
    assert store.window(["Demo News"], T18 + 10, T18) == {}  # reversed window
    assert store.window([], T18, T18 + 3600) == {}
    # the "Broken time" and untitled programmes were dropped at parse time
    got = store.window(["Demo Sport"], T18, T18 + 6 * 3600)
    assert [p.title for p in got["Demo Sport"]] == ["Demo Match"]


async def test_window_never_raises_when_the_database_fails(store: GuideStore) -> None:
    await _loaded(store)
    store.close()
    assert store.window(["Demo News"], T18, T18 + 3600) == {}


async def test_window_two_names_for_one_guide_channel_and_duplicates(store: GuideStore) -> None:
    await _loaded(store)
    got = store.window(["Demo News", "UK | Demo News HD", "Demo News"], T18, T18 + 3600)
    assert list(got) == ["Demo News", "UK | Demo News HD"]
    assert got["Demo News"] == got["UK | Demo News HD"]


async def test_a_huge_or_endless_guide_is_refused(
    store: GuideStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from iptv_core import guide as guide_module

    monkeypatch.setattr(guide_module, "MAX_DOWNLOAD", 100)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        with pytest.raises(GuideError, match="too large"):
            await store.refresh(URL)
    assert store.is_stale()  # nothing was stored
    monkeypatch.setattr(guide_module, "MAX_DOWNLOAD", 10**9)
    monkeypatch.setattr(guide_module, "DOWNLOAD_DEADLINE", 0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return httpx.Response(200, content=GUIDE)

    with respx.mock:
        respx.get(URL).mock(side_effect=slow)
        with pytest.raises(GuideError, match="too long"):
            await store.refresh(URL)


async def test_lookups_use_the_providers_guide_id(store: GuideStore) -> None:
    await _loaded(store)
    odd = "XX: Completely other name"
    now, _ = store.now_next(odd, at=T18 + 1800, epg_id="demo-news")
    assert now is not None and now.title == "Evening Demo Bulletin"
    assert store.now_next(odd, at=T18 + 1800) == (None, None)
    got = store.window([odd, "Other"], T18, T18 + 3600, {odd: "DEMO-NEWS"})
    assert list(got) == [odd]


async def test_window_of_gives_repeated_names_their_own_guide_by_stream_id(
    store: GuideStore,
) -> None:
    await _loaded(store)
    same = "Demo News"  # two provider channels share this name
    got = store.window_of(
        [(1, same, "demo-sport"), (2, same, None), (3, "Unknown", None)], T18, T18 + 4 * 3600
    )
    assert set(got) == {1, 2}  # the unknown channel is left out
    assert {p.channel_id for p in got[1]} == {"demo-sport"}  # its own id won over the name
    assert {p.channel_id for p in got[2]} != {"demo-sport"}  # the twin used the name


async def test_window_of_same_id_twice_and_bad_input(store: GuideStore) -> None:
    await _loaded(store)
    got = store.window_of([(1, "a", "demo-news"), (2, "b", "demo-news")], T18, T18 + 3600)
    assert [p.title for p in got[1]] == [p.title for p in got[2]]  # same guide, both rows
    assert store.window_of([(1, "a", "demo-news")], T18 + 10, T18) == {}  # reversed window
    assert store.window_of([], T18, T18 + 3600) == {}


async def test_window_of_handles_many_ids_and_a_failing_database(store: GuideStore) -> None:
    await _loaded(store)
    many = [(i, f"Channel {i}", None) for i in range(1200)] + [(9999, "Demo News", None)]
    assert set(store.window_of(many, T18, T18 + 3600)) == {9999}  # chunked, only one matches
    store._db.close()  # a database problem gives nothing, never an error
    assert store.window_of([(1, "Demo News", None)], T18, T18 + 3600) == {}
