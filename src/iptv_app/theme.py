"""Themes are data (ADR 0013). Views use colour roles (``ft.Colors.PRIMARY``), never literals.

To add a theme, define a ``Theme`` and list it in ``THEMES``: no view needs to change.
"""

from __future__ import annotations

from dataclasses import dataclass

import flet as ft


@dataclass(frozen=True)
class Palette:
    """Every colour a theme must provide, as ``#RRGGBB``."""

    background: str
    rail: str
    card: str
    selected: str
    outline: str
    text: str
    quiet_text: str  # secondary text: readable on background, card and selected
    accent: str
    on_accent: str
    notice: str  # warnings and the live badge
    on_notice: str
    error: str
    on_error: str


@dataclass(frozen=True)
class Theme:
    key: str  # saved in settings, so never change it
    name: str  # shown to people
    palette: Palette


LATE_SHOW = Theme(
    key="late_show",
    name="Late Show",
    palette=Palette(
        background="#1C1220",
        rail="#150D18",
        card="#281B2D",
        selected="#3A2A40",
        outline="#4A374F",
        text="#F9EFF1",
        quiet_text="#C6B1C1",
        accent="#FFB199",
        on_accent="#3A1410",
        notice="#FF8FA0",
        on_notice="#3A0A14",
        error="#FF7B72",
        on_error="#3A0705",
    ),
)

THEMES: dict[str, Theme] = {theme.key: theme for theme in (LATE_SHOW,)}
DEFAULT = LATE_SHOW


def find_theme(key: str) -> Theme:
    """The theme saved in settings, or the default if this version doesn't have it."""
    return THEMES.get(key, DEFAULT)


def color_scheme(p: Palette) -> ft.ColorScheme:
    """The palette as Material roles, so built-in controls match without extra work."""
    return ft.ColorScheme(
        primary=p.accent,
        on_primary=p.on_accent,
        primary_container=p.selected,
        on_primary_container=p.text,
        secondary=p.accent,
        on_secondary=p.on_accent,
        secondary_container=p.selected,
        on_secondary_container=p.text,
        tertiary=p.notice,
        on_tertiary=p.on_notice,
        tertiary_container=p.selected,
        on_tertiary_container=p.text,
        error=p.error,
        on_error=p.on_error,
        error_container=p.selected,
        on_error_container=p.error,
        surface=p.background,
        on_surface=p.text,
        on_surface_variant=p.quiet_text,
        surface_dim=p.rail,
        surface_bright=p.selected,
        surface_container_lowest=p.rail,
        surface_container_low=p.card,
        surface_container=p.card,
        surface_container_high=p.card,
        surface_container_highest=p.selected,
        surface_tint=p.background,
        outline=p.quiet_text,
        outline_variant=p.outline,
        inverse_surface=p.text,
        on_inverse_surface=p.background,
        inverse_primary=p.on_accent,
        shadow="#000000",
        scrim="#000000",
    )


def apply_theme(page: ft.Page, theme: Theme) -> None:
    """Colour the whole app. Safe to call again later with another theme."""
    page.theme_mode = ft.ThemeMode.DARK
    page.dark_theme = ft.Theme(
        color_scheme=color_scheme(theme.palette), scaffold_bgcolor=theme.palette.background
    )
