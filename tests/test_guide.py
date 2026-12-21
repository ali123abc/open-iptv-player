from __future__ import annotations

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
