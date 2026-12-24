"""Pieces shared by the main screens, so Live TV, Movies, Series and Search match."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Sequence
from types import SimpleNamespace
from typing import Any

import flet as ft

from iptv_app.theme import metrics
from iptv_core.cache import SyncProgress

RAIL_WIDTH = 96
CATEGORY_WIDTH = 236
CATEGORY_HEIGHT = 48

Handler = Callable[[Any], Awaitable[None]]


class SideRail(ft.Container):
    """The sections down the left edge. Each is a button, so the one under a remote's focus
    shows a thick outline (the stock rail showed nothing on a Fire TV)."""

    def __init__(self, on_change: Handler) -> None:
        super().__init__(width=RAIL_WIDTH, bgcolor=ft.Colors.SURFACE_DIM)
        self.labels = ["Live TV", "Movies", "Series", "Search", "Settings"]
        self.icons = [
            ft.Icons.LIVE_TV,
            ft.Icons.MOVIE_OUTLINED,
            ft.Icons.TV,
            ft.Icons.SEARCH,
            ft.Icons.SETTINGS_OUTLINED,
        ]
        self.on_change_handler = on_change
        self._selected = 0
        self.buttons = [self._button(i) for i in range(len(self.labels))]
        self.content = ft.Column(
            [ft.Container(height=metrics().gap_small), *self.buttons],
            spacing=metrics().gap_tiny,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self._paint()

    def _button(self, index: int) -> ft.TextButton:
        async def click(_: ft.Event[ft.TextButton]) -> None:
            self.selected_index = index
            with contextlib.suppress(RuntimeError):  # not on a page yet, as in tests
                self.update()
            await self.on_change_handler(SimpleNamespace(control=self))

        column = ft.Column(
            [
                ft.Icon(self.icons[index], size=24),
                ft.Text(self.labels[index], theme_style=ft.TextThemeStyle.LABEL_SMALL),
            ],
            spacing=2,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        button = focus_tile(column, click, height=64, padding=ft.Padding.symmetric(horizontal=4))
        button.width = RAIL_WIDTH - 12
        return button

    @property
    def selected_index(self) -> int:
        return self._selected

    @selected_index.setter
    def selected_index(self, index: int) -> None:
        self._selected = index
        self._paint()

    def _paint(self) -> None:
        for i, button in enumerate(self.buttons):
            set_selected(button, i == self._selected)


def side_rail(on_change: Handler) -> SideRail:
    return SideRail(on_change)


def search_field(hint: str, on_change: Handler, autofocus: bool = False) -> ft.TextField:
    return ft.TextField(
        hint_text=hint,
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
        expand=True,
        autofocus=autofocus,
        filled=True,
        fill_color=ft.Colors.SURFACE_CONTAINER,
        border_radius=metrics().radius * 2,
        border_color=ft.Colors.TRANSPARENT,
        focused_border_color=ft.Colors.PRIMARY,
        on_change=on_change,
    )


def section_header(title: str, search: ft.Control, actions: Sequence[ft.Control] = ()) -> ft.Row:
    """Title, search box, then actions: the same in every section."""
    return ft.Row(
        [ft.Text(title, theme_style=ft.TextThemeStyle.HEADLINE_LARGE), search, *actions],
        spacing=metrics().gap,
    )


def _tile_style(selected: bool, bgcolor: str | None) -> ft.ButtonStyle:
    """A row or tile that shows where the remote is: a thick accent outline and a tint.

    Flutter's own focus overlay did not show on a Fire TV, but a button's focused state does.
    """
    radius = metrics().radius
    return ft.ButtonStyle(
        bgcolor=ft.Colors.SECONDARY_CONTAINER if selected else bgcolor,
        color=ft.Colors.ON_SURFACE,
        overlay_color={
            ft.ControlState.FOCUSED: ft.Colors.with_opacity(0.25, ft.Colors.PRIMARY),
            ft.ControlState.HOVERED: ft.Colors.with_opacity(0.12, ft.Colors.PRIMARY),
        },
        side={
            ft.ControlState.FOCUSED: ft.BorderSide(3, ft.Colors.PRIMARY),
            ft.ControlState.DEFAULT: ft.BorderSide(0, ft.Colors.TRANSPARENT),
        },
        shape=ft.RoundedRectangleBorder(radius=radius),
        padding=ft.Padding.symmetric(horizontal=metrics().gap, vertical=0),
        alignment=ft.Alignment.CENTER_LEFT,
    )


def focus_tile(
    content: ft.Control,
    on_click: Handler,
    *,
    selected: bool = False,
    bgcolor: str | None = None,
    height: float | None = None,
    margin: ft.MarginValue | None = None,
    tooltip: str | None = None,
    padding: ft.PaddingValue | None = None,
) -> ft.TextButton:
    """A clickable row or tile with a clear focus outline for a TV remote."""
    style = _tile_style(selected, bgcolor)
    if padding is not None:
        style.padding = padding
    return ft.TextButton(
        content=content,
        on_click=on_click,
        style=style,
        height=height,
        tooltip=tooltip,
        data={"bgcolor": bgcolor, "selected": selected},
        margin=margin,
    )


def set_selected(tile: ft.TextButton, selected: bool) -> None:
    """Mark a focus_tile as the open one."""
    data = tile.data or {}
    data["selected"] = selected
    assert isinstance(tile.style, ft.ButtonStyle)
    tile.style.bgcolor = ft.Colors.SECONDARY_CONTAINER if selected else data.get("bgcolor")
    tile.data = data


def is_selected(tile: ft.Control) -> bool:
    return bool(isinstance(tile.data, dict) and tile.data.get("selected"))


def category_tile(
    name: str, selected: bool, on_click: Handler, icon: ft.IconData | None = None
) -> ft.TextButton:
    label = ft.Text(name, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
    row: list[ft.Control] = [ft.Icon(icon, size=18)] if icon else []
    return focus_tile(
        ft.Row([*row, label], spacing=metrics().gap_small),
        on_click,
        selected=selected,
        height=CATEGORY_HEIGHT,
    )


def skeleton_rows(count: int = 12, height: int = 64) -> list[ft.Control]:
    """Grey bars shown in place of a list that is loading for the first time."""
    return [
        ft.Container(
            height=height - metrics().gap,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border_radius=metrics().radius,
            margin=ft.Margin.only(bottom=metrics().gap),
        )
        for _ in range(count)
    ]


def skeleton_tiles(count: int = 18) -> list[ft.Control]:
    """Grey poster shapes shown in place of a grid that is loading for the first time."""
    return [
        ft.Container(bgcolor=ft.Colors.SURFACE_CONTAINER, border_radius=metrics().radius_small)
        for _ in range(count)
    ]


def try_again_button(on_click: Handler) -> ft.TextButton:
    """Hidden until a load fails; offers another go."""
    return ft.TextButton("Try again", icon=ft.Icons.REFRESH, on_click=on_click, visible=False)


def sync_progress_text(noun: str, progress: SyncProgress) -> str:
    """What a first load has fetched so far, from real counts (no guessed percentage)."""
    if progress.total == 0:
        return f"Loading {noun}…"
    return (
        f"Loading {noun}… {progress.done} of {progress.total} categories, "
        f"{progress.items:,} titles so far"
    )


def sync_progress_fraction(progress: SyncProgress) -> float | None:
    """0..1 share of categories fetched, or ``None`` while the category list is unknown."""
    return progress.done / progress.total if progress.total else None
