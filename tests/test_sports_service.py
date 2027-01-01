"""The Sports page's data: no guide, a failing guide, reuse for a minute, the window asked for."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from iptv_app.football_service import PAGE, all_live_channels
from iptv_app.guide_service import Guide
from iptv_app.sports_service import REUSE_FOR, SportsService
from iptv_core.cache import Catalogue
from iptv_core.epg import Programme
from iptv_core.models import Category, LiveChannel

NOW = 1_000_000.0
CH = LiveChannel(stream_id=1, name="Demo Sport 1", category_id="1", epg_channel_id="sport1.demo")
OTHER = LiveChannel(stream_id=2, name="Demo Film", category_id="1")


class FakeGuide:
    def __init__(self, listings: dict[int, list[Programme]] | None = None, fail: bool = False):
        self.enabled = True
        self.listings = listings or {}
        self.fail = fail
        self.calls: list[tuple[list[tuple[int | str, str, str | None]], float, float]] = []

    async def window_of(
        self, entries: Any, start: float, end: float
    ) -> dict[int | str, list[Programme]]:
        self.calls.append((list(entries), start, end))
        if self.fail:
            raise RuntimeError("boom")
        return dict(self.listings)


MATCH = Programme("x", NOW + 3600, NOW + 10800, "Premier League: Northgate v Seaview")


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def fill(cat: Catalogue, channels: list[LiveChannel]) -> None:
    await cat.store("live", [Category(category_id="1", category_name="Sport")], {"1": channels})


def make(cat: Catalogue, guide: FakeGuide | None, clock: list[float]) -> SportsService:
    return SportsService(cat, lambda: cast(Guide | None, guide), clock=lambda: clock[0])


async def test_without_a_guide_nothing_is_asked(cat: Catalogue) -> None:
    await fill(cat, [CH])
    guide = FakeGuide()
    guide.enabled = False
    for g in (None, guide):
        result = await make(cat, g, [NOW]).load()
        assert not result.has_guide and result.fixtures == []
    assert guide.calls == []


async def test_a_failing_guide_gives_an_empty_page_and_is_retried(cat: Catalogue) -> None:
    await fill(cat, [CH])
    guide = FakeGuide(fail=True)
    service = make(cat, guide, [NOW])
    result = await service.load()
    assert result.has_guide and result.fixtures == []
    await service.load()
    assert len(guide.calls) == 2


async def test_result_is_reused_for_a_minute_and_forget_clears_it(cat: Catalogue) -> None:
    await fill(cat, [CH, OTHER])
    guide = FakeGuide({CH.stream_id: [MATCH]})
    clock = [NOW]
    service = make(cat, guide, clock)
    first = await service.load()
    clock[0] = NOW + REUSE_FOR - 0.1
    assert await service.load() is first
    clock[0] = NOW + REUSE_FOR
    assert await service.load() is not first
    service.forget()
    await service.load()
    assert len(guide.calls) == 3


async def test_asks_for_two_days_with_guide_ids_and_builds_fixtures(cat: Catalogue) -> None:
    await fill(cat, [CH, OTHER])
    recap = Programme("x", NOW + 7200, NOW + 9000, "Premier League Highlights")
    guide = FakeGuide({CH.stream_id: [MATCH, recap]})
    result = await make(cat, guide, [NOW]).load()
    entries, start, end = guide.calls[0]
    assert sorted(entries, key=str) == [
        (1, "Demo Sport 1", "sport1.demo"),
        (2, "Demo Film", None),
    ]  # every channel is asked for by its own id, with its guide id if it has one
    assert (start, end) == (NOW, NOW + 2 * 86400)
    assert [f.label for f in result.fixtures] == ["Northgate v Seaview"]
    assert [h.title for h in result.highlights] == ["Premier League Highlights"]


async def test_all_live_channels_pages_and_merges_duplicates(cat: Catalogue) -> None:
    many = [LiveChannel(stream_id=i, name=f"C{i}", category_id="1") for i in range(PAGE)]
    await fill(cat, [*many, many[0]])  # PAGE + 1 rows: a second page, one repeat
    found = await all_live_channels(cat)
    assert len(found) == PAGE
