"""Guide grid state: layout, selection and window moves, off-screen."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import respx

from iptv_app.guide_grid import HOUR, WINDOW, GuideGrid, half_hour_before, layout
from iptv_app.guide_service import Guide
from iptv_core.epg import Programme
from iptv_core.guide import GuideStore
from iptv_core.models import LiveChannel

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T1830 = datetime(2026, 12, 21, 18, 30, tzinfo=UTC).timestamp()
T1800 = T1830 - 1800
NEWS = LiveChannel(stream_id=1, name="UK | Demo News HD", category_id="1")
SPORT = LiveChannel(stream_id=2, name="Demo Sport", category_id="1")
NONE = LiveChannel(stream_id=3, name="Demo Unknown", category_id="1")


def prog(start: float, stop: float, title: str = "x") -> Programme:
    return Programme("c", start, stop, title, None)


def test_half_hour_before() -> None:
    assert half_hour_before(T1830 + 600) == T1830
    assert half_hour_before(T1830 - 1) == T1800


def test_layout_fills_the_window_with_gaps_and_clips() -> None:
    progs = [prog(T1800 - 600, T1800 + 600), prog(T1800 + 1800, T1800 + 9000)]
    cells = layout(progs, T1800, T1800 + WINDOW)
    assert [(c.start - T1800, c.stop - T1800, c.programme is None) for c in cells] == [
        (0, 600, False),
        (600, 1800, True),
        (1800, 7200, False),
    ]
    assert sum(c.minutes for c in cells) == 120


def test_layout_empty_and_overlapping_data() -> None:
    (gap,) = layout([], T1800, T1800 + WINDOW)
    assert gap.programme is None and gap.minutes == 120
    progs = [prog(T1800, T1800 + 3600, "a"), prog(T1800 + 1800, T1800 + 3600, "b")]
    cells = layout(progs, T1800, T1800 + 3600)
    assert [c.programme and c.programme.title for c in cells] == ["a"]  # b was inside a


@pytest.fixture
async def grid(tmp_path: Path) -> AsyncIterator[GuideGrid]:
    store = GuideStore(tmp_path / "g.sqlite3", clock=lambda: T1830)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    g = GuideGrid(Guide(store, URL), clock=lambda: T1830)
    g.reset([NEWS, SPORT, NONE])
    await g.load()
    yield g
    store.close()


async def test_rows_and_the_now_marker(grid: GuideGrid) -> None:
    assert grid.start == T1830 and grid.end == T1830 + WINDOW
    news, sport, none = grid.rows
    assert [c.programme and c.programme.title for c in news.cells] == [
        "Evening Demo Bulletin",
        "Demo Weather",
        None,
    ]
    assert [c.programme and c.programme.title for c in sport.cells] == [None, "Demo Match", None]
    assert none.cells[0].programme is None
    assert grid.matched == 2
    assert grid.now_fraction() == 0
    assert grid.selected_channel == NEWS


async def test_moving_across_programmes_and_shifting_the_window(grid: GuideGrid) -> None:
    cell = grid.selected_cell()
    assert cell and cell.programme and cell.programme.title == "Evening Demo Bulletin"
    assert grid.move_across(1) is False
    nxt = grid.selected_cell()
    assert nxt and nxt.programme and nxt.programme.title == "Demo Weather"
    assert grid.move_across(1) is False  # the trailing gap
    assert grid.move_across(1) is True  # off the right edge: the window moves on
    assert grid.start == T1830 + HOUR
    await grid.load()
    assert grid.selected_cell() is not None
    assert grid.move_across(-1) is True and grid.start == T1830  # and back


async def test_cannot_move_earlier_than_the_stored_guide(grid: GuideGrid) -> None:
    assert grid.shift(-1) is True  # 17:30 → 18:00 is the floor, so only 18:30 → 17:30
    assert grid.shift(-3) is True and grid.start == T1830 - 2 * HOUR
    assert grid.shift(-1) is False


async def test_rows_clamp_and_pick_the_cell_at_the_focus_time(grid: GuideGrid) -> None:
    grid.move_row(-1)
    assert grid.row == 0
    grid.move_row(1)
    cell = grid.selected_cell()
    assert cell and cell.programme is None  # sport has nothing at 18:30 in the fixture
    grid.move_row(10)
    assert grid.row == 2 and grid.selected_channel == NONE


async def test_no_guide_or_failure_gives_empty_rows(tmp_path: Path) -> None:
    g = GuideGrid(None, clock=lambda: T1830)
    g.reset([NEWS])
    await g.load()
    assert not g.enabled and g.matched == 0 and g.rows[0].cells[0].programme is None
    g.reset([])
    assert g.selected_channel is None and g.selected_cell() is None
    assert g.move_across(1) is False


async def test_jump_to_now(grid: GuideGrid) -> None:
    grid.shift(1)
    assert grid.jump_to_now() is True and grid.start == T1830 and grid.row == 0


async def test_guide_window_is_empty_without_a_source_and_never_raises(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import sqlite3

    store = GuideStore(tmp_path / "w.sqlite3", clock=lambda: T1830)
    assert await Guide(store, "").window(["Demo News"], T1800, T1800 + WINDOW) == {}

    def broken(*_: object) -> dict[str, list[Programme]]:
        raise sqlite3.OperationalError(URL)

    store.window = broken  # type: ignore[method-assign]
    assert await Guide(store, URL).window(["Demo News"], T1800, T1800 + WINDOW) == {}
    assert "demo_pass" not in caplog.text and "OperationalError" in caplog.text
    g = GuideGrid(Guide(store, URL), clock=lambda: T1830)
    g.reset([NEWS])
    await g.load()
    assert g.matched == 0 and g.enabled
    store.close()


async def test_now_marker_edges_and_window_limits(grid: GuideGrid) -> None:
    assert grid.now_fraction() == 0
    grid.start += HOUR
    assert grid.now_fraction() is None  # the window starts after now
    grid.start = T1830 - WINDOW
    assert grid.now_fraction() == 1.0 and grid.end == T1830
    grid.start = T1830
    for _ in range(60):
        grid.shift(1)
    assert grid.start == T1830 + 46 * HOUR and grid.shift(1) is False  # the stored guide ends
    assert grid.end - 1 >= grid.focus >= grid.start  # the selection stays on screen


async def test_move_left_inside_the_window_and_at_the_start_limit(grid: GuideGrid) -> None:
    grid.move_across(1)  # to Demo Weather
    assert grid.move_across(-1) is False
    cell = grid.selected_cell()
    assert cell and cell.programme and cell.programme.title == "Evening Demo Bulletin"
    grid.start = T1830 - 2 * HOUR  # the earliest the store keeps
    grid.focus = grid.start
    assert grid.move_across(-1) is False  # nowhere earlier to go
    grid.start, grid.focus = T1830 + 46 * HOUR, T1830 + 47 * HOUR
    assert grid.move_across(1) is False  # nor later


def test_odd_cells_and_times() -> None:
    assert half_hour_before(T1830 + 15 * 60) == T1830
    progs = [prog(T1800 - 900, T1800 - 600), prog(T1800 + 600, T1800 + 600)]
    cells = layout(progs, T1800, T1800 + 3600)
    assert len(cells) == 1 and cells[0].programme is None  # outside or empty: only a gap
    tiny = layout([prog(T1800, T1800 + 5)], T1800, T1800 + 3600)[0]
    assert tiny.minutes == 1  # never a zero-width block


async def test_load_matches_on_the_providers_guide_id(grid: GuideGrid) -> None:
    odd = LiveChannel(stream_id=9, name="XX: Another name", epg_channel_id="demo-news")
    grid.reset([odd])
    await grid.load()
    assert grid.matched == 1
    assert grid.rows[0].cells[0].programme is not None


async def test_channels_with_the_same_name_each_get_their_own_guide(grid: GuideGrid) -> None:
    twin_news = LiveChannel(stream_id=10, name="Demo Sport", epg_channel_id="demo-news")
    twin_sport = LiveChannel(stream_id=11, name="Demo Sport")  # no id: matched by name
    plus_one = LiveChannel(stream_id=12, name="Demo News +1")  # name only, its own guide channel
    grid.reset([twin_news, twin_sport, plus_one])
    await grid.load()
    first, second, third = grid.rows
    assert first.cells[0].programme is not None
    assert first.cells[0].programme.title == "Evening Demo Bulletin"  # its own id beat the name
    titles = [c.programme and c.programme.title for c in second.cells]
    assert "Demo Match" in titles  # the twin without an id used the name
    assert third.cells[0].programme is None or third.cells[0].programme.title != (
        "Evening Demo Bulletin"
    )  # "+1" never takes the base channel's programmes
    assert grid.matched >= 2
    assert grid.rows_for(0)[0].programme is not None  # the drawn-row path agrees
