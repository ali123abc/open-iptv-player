"""The rail, search box, header and category rows that every section shares."""

from __future__ import annotations

from pathlib import Path

import flet as ft

from iptv_app.theme import metrics
from iptv_app.views.parts import (
    category_tile,
    focus_tile,
    is_selected,
    search_field,
    section_header,
    side_rail,
)

VIEWS = Path(__file__).parent.parent / "src" / "iptv_app" / "views"


async def _noop(*_: object) -> None:
    return None


async def test_rail_lists_the_sections_and_marks_the_open_one() -> None:
    chosen: list[int] = []

    async def on_change(e: object) -> None:
        chosen.append(e.control.selected_index)  # type: ignore[attr-defined]

    rail = side_rail(on_change)
    assert rail.labels == ["Live TV", "Movies", "Series", "Search", "Settings"]
    assert [is_selected(b) for b in rail.buttons] == [True, False, False, False, False]
    rail.selected_index = 3
    assert [is_selected(b) for b in rail.buttons] == [False, False, False, True, False]
    await rail.buttons[1].on_click(None)  # type: ignore[misc, arg-type]
    assert chosen == [1] and rail.selected_index == 1


def test_focused_tiles_get_a_thick_outline_and_tint() -> None:
    tile = focus_tile(ft.Text("x"), _noop)
    style = tile.style
    assert isinstance(style, ft.ButtonStyle) and isinstance(style.side, dict)
    focused = style.side[ft.ControlState.FOCUSED]
    assert focused.width >= 3 and focused.color == ft.Colors.PRIMARY
    assert isinstance(style.overlay_color, dict) and ft.ControlState.FOCUSED in style.overlay_color


def test_header_puts_title_then_search_then_actions() -> None:
    search, action = search_field("Search demo", _noop), ft.IconButton(ft.Icons.REFRESH)
    row = section_header("Demo", search, [action])
    title = row.controls[0]
    assert isinstance(title, ft.Text) and title.value == "Demo"
    assert row.controls[1:] == [search, action]


def test_search_field_shows_keyboard_focus() -> None:
    field = search_field("Search demo", _noop)
    assert field.on_change is _noop
    assert field.focused_border_color == ft.Colors.PRIMARY
    assert field.border_radius == metrics().radius * 2


def test_category_tile_selection_and_icon() -> None:
    plain = category_tile("Drama", False, _noop)
    starred = category_tile("Favourites", True, _noop, ft.Icons.STAR)
    assert not is_selected(plain) and is_selected(starred)
    assert isinstance(starred.content, ft.Row)
    assert [type(c) for c in starred.content.controls] == [ft.Icon, ft.Text]
    assert [type(c) for c in plain.content.controls] == [ft.Text]  # type: ignore[union-attr]


def test_every_section_uses_the_shared_header() -> None:
    for name in ("live", "vod", "search"):
        source = (VIEWS / f"{name}.py").read_text("utf-8")
        assert "section_header(" in source and "search_field(" in source, name
