"""The rail, search box, header and category rows that every section shares."""

from __future__ import annotations

from pathlib import Path

import flet as ft

from iptv_app.theme import metrics
from iptv_app.views.parts import category_tile, search_field, section_header, side_rail

VIEWS = Path(__file__).parent.parent / "src" / "iptv_app" / "views"


async def _noop(*_: object) -> None:
    return None


def test_rail_lists_the_sections_and_marks_the_open_one() -> None:
    rail = side_rail(_noop)
    assert [d.label for d in rail.destinations] == [
        "Live TV",
        "Guide",
        "Sports",
        "Movies",
        "Series",
        "Search",
        "Downloads",
        "Settings",
    ]
    assert rail.selected_index == 0
    assert rail.on_change is _noop
    # The selected icon sits on the accent colour, so it needs the matching text colour.
    assert rail.indicator_color == ft.Colors.PRIMARY
    for destination in rail.destinations:
        assert isinstance(destination.selected_icon, ft.Icon)
        assert destination.selected_icon.color == ft.Colors.ON_PRIMARY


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
    assert plain.leading is None and not plain.selected
    assert isinstance(starred.leading, ft.Icon) and starred.selected


def test_every_section_uses_the_shared_header() -> None:
    for name in ("live", "vod", "search"):
        source = (VIEWS / f"{name}.py").read_text("utf-8")
        assert "section_header(" in source and "search_field(" in source, name
