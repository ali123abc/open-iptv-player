"""The Guide tab off-screen: drawing, keys, playing and the empty messages."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import flet as ft
import pytest
import respx

from iptv_app.guide_grid import GuideGrid
from iptv_app.guide_service import Guide
from iptv_app.views.guide import NO_CHANNELS, NO_DATA, NO_GUIDE, GuideView
from iptv_core.guide import GuideStore
from iptv_core.models import LiveChannel

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T1830 = datetime(2026, 12, 21, 18, 30, tzinfo=UTC).timestamp()
NEWS = LiveChannel(stream_id=1, name="UK | Demo News HD", category_id="1")
OTHER = LiveChannel(stream_id=2, name="Demo Unknown", category_id="1")


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[GuideStore]:
    s = GuideStore(tmp_path / "g.sqlite3", clock=lambda: T1830)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await s.refresh(URL)
    yield s
    s.close()


def _view(guide: Guide | None, channels: list[LiveChannel], played: list[LiveChannel]) -> GuideView:
    async def play(channel: LiveChannel) -> None:
        played.append(channel)

    view = GuideView(GuideGrid(guide, clock=lambda: T1830), lambda: channels, play, lambda: None)
    view.update = lambda: None  # type: ignore[method-assign]  # not on a page
    return view


def _titles(view: GuideView, index: int) -> list[str | None]:
    row = cast(ft.Row, view.rows.controls[index])
    out: list[str | None] = []
    for cell in row.controls[1:]:
        content = cast(ft.Container, cell).content
        out.append(cast(ft.Text, cast(ft.Column, content).controls[0]).value if content else None)
    return out


async def test_grid_shows_programmes_and_the_selection(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [NEWS, OTHER], [])
    await view.open()
    assert _titles(view, 0) == ["Evening Demo Bulletin", "Demo Weather", None]
    assert _titles(view, 1) == [None]
    assert view.message.value == ""
    assert view.status.value == "1 of 2 channels have guide data in this time"
    cells = cast(ft.Row, view.rows.controls[0]).controls[1:]
    assert cast(ft.Container, cells[0]).border is not None  # the selected programme
    assert cast(ft.Container, cells[1]).border is None
    assert [c.expand for c in cells] == [30, 30, 60]  # blocks are as wide as they last


async def test_keys_move_and_ok_plays(store: GuideStore) -> None:
    played: list[LiveChannel] = []
    view = _view(Guide(store, URL), [NEWS, OTHER], played)
    await view.open()
    assert await view.handle_key("Arrow Right")
    cells = cast(ft.Row, view.rows.controls[0]).controls[1:]
    assert cast(ft.Container, cells[1]).border is not None
    assert await view.handle_key("Arrow Down")
    assert await view.handle_key("Enter")
    assert played == [OTHER]
    assert await view.handle_key("Arrow Up")
    for _ in range(2):  # Weather is already selected: the gap after it, then off the edge
        await view.handle_key("Arrow Right")
    assert view.grid.start == T1830 + 3600  # moved off the edge: the window moved on
    assert not await view.handle_key("X")


async def test_clicking_a_programme_plays_its_channel(store: GuideStore) -> None:
    played: list[LiveChannel] = []
    view = _view(Guide(store, URL), [NEWS, OTHER], played)
    await view.open()
    cell = cast(ft.Container, cast(ft.Row, view.rows.controls[0]).controls[2])
    await cell.on_click(None)  # type: ignore[arg-type, misc]
    assert played == [NEWS] and view.grid.row == 0


async def test_back_from_the_player_keeps_the_place(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [NEWS, OTHER], [])
    await view.open()
    await view.handle_key("Arrow Down")
    await view.handle_key("Arrow Right")
    start, row = view.grid.start, view.grid.row
    await view.open()  # the tab is chosen again with the same category
    assert (view.grid.start, view.grid.row) == (start, row)
    view._channels = lambda: [OTHER]  # another category was opened in Live TV
    await view.open()
    assert view.grid.row == 0 and view.grid.channels == [OTHER]


async def test_empty_messages(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [], [])
    await view.open()
    assert view.message.value == NO_CHANNELS and not view.rows.controls
    played: list[LiveChannel] = []
    empty = _view(Guide(store, URL), [], played)
    await empty.open()
    assert await empty.handle_key("Enter") and played == []  # nothing selected
    nothing = _view(None, [NEWS], [])
    await nothing.open()
    assert nothing.message.value == NO_GUIDE and nothing.status.value == ""
    await nothing.guide_updated(Guide(store, URL))
    assert nothing.message.value == ""
    unmatched = _view(Guide(store, URL), [OTHER], [])
    await unmatched.open()
    assert unmatched.message.value == NO_DATA
    assert unmatched.add_source.visible
    assert nothing.message.value == "" and not nothing.add_source.visible


async def test_now_marker_only_when_now_is_in_the_window(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [NEWS], [])
    await view.open()
    assert view.marker.content is not None
    await view.handle_key("Arrow Right")
    await view.handle_key("Arrow Right")
    await view.handle_key("Arrow Right")
    assert view.grid.start == T1830 + 3600 and view.marker.content is None


async def test_edges_and_empty_cells(store: GuideStore) -> None:
    played: list[LiveChannel] = []
    view = _view(Guide(store, URL), [NEWS, OTHER], played)
    await view.open()
    await view.handle_key("Arrow Up")
    assert view.grid.row == 0  # nothing above the first channel
    await view.handle_key("Arrow Down")
    await view.handle_key("Arrow Down")
    assert view.grid.row == 1  # nor below the last
    gap = cast(ft.Container, cast(ft.Row, view.rows.controls[1]).controls[1])
    assert gap.on_click is None and played == []  # an empty block cannot be played
    view.grid.row, view.grid.start = 0, T1830 + 3600
    view.grid.focus = view.grid.start
    await view.handle_key("Arrow Left")
    assert view.grid.start == T1830  # off the start of the window: an hour back


async def test_a_slow_old_load_does_not_redraw(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [NEWS], [])
    await view.open()
    draws: list[int] = []
    original = view._draw
    view._draw = lambda: (draws.append(1), original())[1]  # type: ignore[method-assign]
    view._loads += 1  # a newer lookup started while this one was running
    real_load = view.grid.load

    async def slow() -> None:
        await real_load()
        view._loads += 1

    view.grid.load = slow  # type: ignore[method-assign]
    await view._load()
    assert draws == []


async def test_guide_going_away_and_updates_before_opening(store: GuideStore) -> None:
    view = _view(Guide(store, URL), [NEWS], [])
    await view.guide_updated(Guide(store, URL))  # not opened yet: nothing to load
    assert view._opened_for is None and not view.rows.controls
    await view.open()
    await view.guide_updated(None)
    assert view.message.value == NO_GUIDE


async def test_the_add_address_button_shows_with_no_guide_and_opens_the_dialog(
    store: GuideStore,
) -> None:
    opened: list[int] = []

    async def play(channel: LiveChannel) -> None:
        return None

    view = GuideView(
        GuideGrid(None, clock=lambda: T1830), lambda: [NEWS], play, lambda: opened.append(1)
    )
    view.update = lambda: None  # type: ignore[method-assign]
    await view.open()
    assert view.message.value == NO_GUIDE and view.add_source.visible
    assert view.add_source.on_click is not None
    view.add_source.on_click(None)  # type: ignore[arg-type]
    assert opened == [1]
    await view.guide_updated(Guide(store, URL))  # a guide with data: the button goes
    assert not view.add_source.visible
