"""Pieces shared by the main screens, so Live TV, Movies, Series and Search match."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import flet as ft

from iptv_app.theme import metrics
from iptv_core.cache import SyncProgress
from iptv_core.models import Movie, Series

RAIL_WIDTH = 96
CATEGORY_WIDTH = 236
CATEGORY_HEIGHT = 48

Handler = Callable[[Any], Awaitable[None]]


async def do_nothing() -> None:
    """Default for optional callbacks that take no arguments."""


def side_rail(on_change: Handler) -> ft.NavigationRail:
    """The sections, with the open one filled in the accent colour."""

    def item(icon: ft.IconData, label: str) -> ft.NavigationRailDestination:
        return ft.NavigationRailDestination(
            icon=icon,
            selected_icon=ft.Icon(icon, color=ft.Colors.ON_PRIMARY),
            label=label,
            padding=ft.Padding.symmetric(vertical=metrics().gap_tiny),
        )

    return ft.NavigationRail(
        selected_index=0,
        label_type=ft.NavigationRailLabelType.ALL,
        min_width=RAIL_WIDTH,
        leading=ft.Container(height=metrics().gap_small),
        bgcolor=ft.Colors.SURFACE_DIM,
        indicator_color=ft.Colors.PRIMARY,
        destinations=[
            item(ft.Icons.LIVE_TV, "Live TV"),
            item(ft.Icons.CALENDAR_VIEW_DAY, "Guide"),
            item(ft.Icons.SPORTS_SOCCER, "Sports"),
            item(ft.Icons.MOVIE_OUTLINED, "Movies"),
            item(ft.Icons.TV, "Series"),
            item(ft.Icons.SEARCH, "Search"),
            item(ft.Icons.DOWNLOAD_OUTLINED, "Downloads"),
            item(ft.Icons.SETTINGS_OUTLINED, "Settings"),
        ],
        on_change=on_change,
    )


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


def category_tile(
    name: str,
    selected: bool,
    on_click: Handler,
    icon: ft.IconData | None = None,
    on_hide: Handler | None = None,
) -> ft.ListTile:
    """A category row; ``on_hide`` adds a small button that hides it from the list."""
    return ft.ListTile(
        trailing=(
            ft.IconButton(
                ft.Icons.VISIBILITY_OFF_OUTLINED,
                icon_size=16,
                tooltip="Hide this category (bring it back in Settings)",
                on_click=on_hide,
            )
            if on_hide
            else None
        ),
        leading=ft.Icon(icon, size=18) if icon else None,
        title=ft.Text(name, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
        dense=True,
        selected=selected,
        on_click=on_click,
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


def poster(item: Movie | Series) -> ft.Control:
    """Artwork cropped to 2:3, or a card with the title when there is none."""
    src = item.stream_icon if isinstance(item, Movie) else item.cover
    icon = ft.Icons.MOVIE_OUTLINED if isinstance(item, Movie) else ft.Icons.TV
    placeholder = ft.Container(
        ft.Column(
            [
                ft.Icon(icon, size=32, color=ft.Colors.ON_SURFACE_VARIANT),
                ft.Text(
                    item.name,
                    theme_style=ft.TextThemeStyle.TITLE_SMALL,
                    text_align=ft.TextAlign.CENTER,
                    max_lines=4,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        alignment=ft.Alignment.CENTER,
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        padding=metrics().gap_small,
    )
    return ft.Container(
        ft.Image(src=src, fit=ft.BoxFit.COVER, error_content=placeholder) if src else placeholder,
        aspect_ratio=2 / 3,
        border_radius=metrics().radius_small,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )
