"""Football now: scan, live check, and the Live TV group, with fake streams only."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import respx

from iptv_app.football_service import NO_FOOTBALL, FootballNow
from iptv_app.guide_service import Guide
from iptv_app.live_browser import FOOTBALL, LiveBrowser
from iptv_app.views.live import LiveView
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.football import LiveChecker
from iptv_core.guide import GuideStore
from iptv_core.models import Category, LiveChannel

GUIDE = (Path(__file__).parent / "fixtures" / "football_guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T1830 = datetime(2026, 12, 21, 18, 30, tzinfo=UTC).timestamp()
CHANNELS = [
    LiveChannel(stream_id=n, name=name, category_id="1")
    for n, name in enumerate(
        ["Demo Sport 1", "Demo Sport 2", "Demo Sport 3", "Demo Sport 4", "Demo Film"], start=1
    )
]


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


@pytest.fixture
async def guide(tmp_path: Path) -> Guide:
    store = GuideStore(tmp_path / "guide.sqlite3", clock=lambda: T1830)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    return Guide(store, URL)


def service(
    cat: Catalogue, guide: Guide | None, alive: set[int], opened: list[int], idle: bool = True
) -> FootballNow:
    async def probe(url: str) -> bool:
        n = int(url.rsplit("/", 1)[1])
        opened.append(n)
        return n in alive

    checker = LiveChecker(
        probe, lambda: idle, lambda c: f"http://xtream.example.invalid/{c.stream_id}"
    )
    return FootballNow(cat, lambda: guide, checker, clock=lambda: T1830)


async def fill(cat: Catalogue, channels: list[LiveChannel] = CHANNELS) -> None:
    await cat.store("live", [Category(category_id="1", category_name="Sport")], {"1": channels})


async def test_guide_picks_live_football_and_the_test_filters(cat: Catalogue, guide: Guide) -> None:
    await fill(cat)
    opened: list[int] = []
    result = await service(cat, guide, {1}, opened).run()  # channel 3 is football but dead
    assert sorted(opened) == [1, 3]  # no highlights, no snooker, no film
    assert [c.name for c in result.channels] == ["Demo Sport 1"]
    guide.store.close()


async def test_nothing_is_opened_while_busy(cat: Catalogue, guide: Guide) -> None:
    await fill(cat)
    opened: list[int] = []
    result = await service(cat, guide, {1, 3}, opened, idle=False).run()
    assert opened == [] and result.channels == []
    assert "playing or downloading" in result.note()
    guide.store.close()


async def test_without_a_guide_the_empty_state_shows(cat: Catalogue) -> None:
    await fill(cat)
    opened: list[int] = []
    result = await service(cat, None, set(), opened).run()
    assert opened == [] and result.note() == NO_FOOTBALL


async def test_without_a_guide_names_are_the_fallback(cat: Catalogue) -> None:
    await fill(cat, [LiveChannel(stream_id=7, name="Premier League 1", category_id="1")])
    result = await service(cat, None, {7}, []).run()
    assert [c.stream_id for c in result.channels] == [7]


async def test_a_broken_scan_is_just_empty(cat: Catalogue) -> None:
    await fill(cat)

    class Boom(Guide):
        async def lookup(self, *a: object, **k: object) -> dict:  # type: ignore[override]
            raise RuntimeError("secret http://xtream.example.invalid/x")

    broken = Boom(GuideStore(":memory:"), URL)
    result = await service(cat, broken, {1}, []).run()
    assert result.channels == [] and result.note() == NO_FOOTBALL


async def _view(cat: Catalogue, client: XtreamClient, run: object) -> LiveView:
    async def noop(*_: object) -> None:
        return None

    view = LiveView(
        LiveBrowser(cat, client, football=run),  # type: ignore[arg-type]
        on_play=noop,
        on_category_opened=noop,
        on_sign_out=noop,
    )
    view.update = lambda: None  # type: ignore[method-assign]
    await view.browser.load_categories()
    await view._show_categories()
    return view


async def test_group_appears_and_fills_as_channels_are_confirmed(
    cat: Catalogue, client: XtreamClient, guide: Guide
) -> None:
    await fill(cat)
    view = await _view(cat, client, service(cat, guide, {1, 3}, []).run)
    assert view.browser.sidebar()[0].category_name == "Football now"
    await view._open(FOOTBALL)
    assert view._football_task is not None
    await view._football_task
    assert [c.name for c in view.browser.channels] == ["Demo Sport 1", "Demo Sport 3"]
    assert view.message.value == ""
    assert len(view.channels.controls) == 2
    guide.store.close()


async def test_empty_group_says_so_and_leaving_cancels_the_check(
    cat: Catalogue, client: XtreamClient
) -> None:
    await fill(cat)
    started = asyncio.Event()

    async def slow(*_: object) -> object:
        started.set()
        await asyncio.sleep(60)

    view = await _view(cat, client, slow)
    await view._open(FOOTBALL)
    await started.wait()
    await view.stop_football()  # what playing a channel does first
    assert view._football_task is not None and view._football_task.cancelled()
    assert "stopped" in view.message.value
    view2 = await _view(cat, client, service(cat, None, set(), []).run)
    await view2._open(FOOTBALL)
    assert view2._football_task is not None
    await view2._football_task
    assert view2.message.value == NO_FOOTBALL


async def test_no_group_without_a_runner(cat: Catalogue, client: XtreamClient) -> None:
    assert FOOTBALL not in {c.category_id for c in LiveBrowser(cat, client).sidebar()}


async def test_every_candidate_is_checked_in_batches_and_progress_is_told(
    cat: Catalogue,
) -> None:
    many = [
        LiveChannel(stream_id=n, name=f"Premier League {n}", category_id="1") for n in range(1, 31)
    ]
    await fill(cat, many)
    opened: list[int] = []

    async def probe(url: str) -> bool:
        opened.append(int(url.rsplit("/", 1)[1]))
        return True

    checker = LiveChecker(
        probe, lambda: True, lambda c: f"http://xtream.example.invalid/{c.stream_id}", cap=12
    )
    found: list[int] = []
    left: list[int] = []
    result = await FootballNow(cat, lambda: None, checker, clock=lambda: T1830).run(
        lambda c: found.append(c.stream_id), left.append
    )
    assert sorted(opened) == list(range(1, 31)) and len(result.channels) == 30
    assert sorted(found) == list(range(1, 31))  # each reported once
    assert left == [18, 6, 0] and result.unchecked == 0


async def test_the_loop_stops_when_the_line_is_needed(cat: Catalogue) -> None:
    many = [
        LiveChannel(stream_id=n, name=f"Premier League {n}", category_id="1") for n in range(1, 31)
    ]
    await fill(cat, many)
    state = {"idle": True}

    async def probe(url: str) -> bool:
        state["idle"] = len(state) > 5  # busy from the first test on
        return True

    checker = LiveChecker(
        probe, lambda: state["idle"], lambda c: f"http://xtream.example.invalid/{c.stream_id}"
    )
    result = await FootballNow(cat, lambda: None, checker, clock=lambda: T1830).run()
    assert result.busy and len(result.channels) == 1
