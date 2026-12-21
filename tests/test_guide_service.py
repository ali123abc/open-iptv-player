from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from iptv_app.guide_service import Guide, NowNext
from iptv_core.epg import Programme
from iptv_core.guide import GUIDE_TTL, GuideStore

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T18 = datetime(2026, 12, 21, 18, tzinfo=UTC).timestamp()


class Clock:
    now = T18 + 1800

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> Iterator[GuideStore]:
    s = GuideStore(tmp_path / "guide.sqlite3", clock=clock)
    yield s
    s.close()


async def test_refresh_when_stale_then_lookup(store: GuideStore, clock: Clock) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        route = respx.get(URL).respond(content=GUIDE)
        assert await guide.refresh_if_stale() is True
        assert await guide.refresh_if_stale() is False  # fresh: no second download
        clock.now += GUIDE_TTL.total_seconds()
        assert await guide.refresh_if_stale() is True
        clock.now = T18 + 1800
        assert await guide.refresh_if_stale(force=True) is True
    assert route.call_count == 3
    found = await guide.lookup(["UK | Demo News HD", "Unknown", "UK | Demo News HD"])
    assert list(found) == ["UK | Demo News HD"]
    news = found["UK | Demo News HD"]
    assert news.now is not None and news.now.title == "Evening Demo Bulletin"
    assert news.next is not None and news.next.title == "Demo Weather"
    assert news.progress(T18 + 1800) == pytest.approx(0.5)


async def test_failures_are_logged_redacted_and_swallowed(
    store: GuideStore, caplog: pytest.LogCaptureFixture
) -> None:
    guide = Guide(store, URL)
    with respx.mock, caplog.at_level(logging.WARNING):
        respx.get(URL).mock(side_effect=httpx.ConnectError(f"cannot reach {URL}"))
        assert await guide.refresh_if_stale() is False
        respx.get(URL).respond(content=b"<tv><programme")
        assert await guide.refresh_if_stale() is False
    assert "Guide update failed" in caplog.text
    assert "demo_pass" not in caplog.text and "demo_user" not in caplog.text
    assert await guide.lookup(["Demo News"]) == {}  # nothing stored: no guide


async def test_no_source_means_no_guide(store: GuideStore) -> None:
    guide = Guide(store, None)
    assert not guide.enabled
    assert await guide.refresh_if_stale(force=True) is False
    assert await guide.lookup(["Demo News"]) == {}


async def test_lookup_survives_a_closed_store(store: GuideStore) -> None:
    store.close()
    assert await Guide(store, URL).lookup(["Demo News"]) == {}


def test_progress_edges() -> None:
    show = Programme("demo-news", 100.0, 200.0, "Demo")
    assert NowNext(show, None).progress(50) == 0.0
    assert NowNext(show, None).progress(250) == 1.0
    assert NowNext(None, show).progress(150) == 0.0
    assert NowNext(Programme("x", 5.0, 5.0, "Zero"), None).progress(5) == 0.0


async def test_unexpected_errors_log_only_their_type(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(GuideStore):
        def is_stale(self, ttl: object = None) -> bool:
            raise RuntimeError(f"boom {URL}")

    broken = Broken(tmp_path / "broken.sqlite3")
    try:
        with caplog.at_level(logging.WARNING):
            assert await Guide(broken, URL).refresh_if_stale() is False
        assert "Guide update failed: RuntimeError" in caplog.text
        assert "demo_pass" not in caplog.text
    finally:
        broken.close()
