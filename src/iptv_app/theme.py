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
class Metrics:
    """Spacing and corners, in pixels. Views read them through ``metrics()``."""

    gap_tiny: int
    gap_small: int
    gap: int
    gap_large: int
    margin: int  # around a whole screen
    radius_small: int  # artwork and logos
    radius: int  # rows, cards and list items


@dataclass(frozen=True)
class Fonts:
    """Family names, each a key of ``FONT_FILES``."""

    title: str
    body: str


@dataclass(frozen=True)
class Theme:
    key: str  # saved in settings, so never change it
    name: str  # shown to people
    palette: Palette
    metrics: Metrics
    fonts: Fonts


FONT_FILES = {
    # Bundled in src/assets, so they load offline. Licences sit beside the files.
    "Newsreader": "fonts/Newsreader-Medium.ttf",
    "Figtree": "fonts/Figtree.ttf",
    "Barlow Condensed": "fonts/BarlowCondensed-SemiBold.ttf",
    "Barlow": "fonts/Barlow-Medium.ttf",
    "Unbounded": "fonts/Unbounded.ttf",
    "Outfit": "fonts/Outfit.ttf",
}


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
    metrics=Metrics(
        gap_tiny=4,
        gap_small=8,
        gap=16,
        gap_large=24,
        margin=24,
        radius_small=10,
        radius=14,
    ),
    fonts=Fonts(title="Newsreader", body="Figtree"),
)

# A broadcast control desk: neutral greys, square corners, tight spacing, one signal colour.
SIGNAL = Theme(
    key="signal",
    name="Signal",
    palette=Palette(
        background="#17191A",
        rail="#0F1111",
        card="#212425",
        selected="#2D3132",
        outline="#3C4244",
        text="#F4F5F3",
        quiet_text="#ABB2B2",
        accent="#F4F5F3",
        on_accent="#17191A",
        notice="#FF7A57",
        on_notice="#2A0B02",
        error="#FF7B72",
        on_error="#3A0705",
    ),
    metrics=Metrics(
        gap_tiny=4,
        gap_small=8,
        gap=12,
        gap_large=16,
        margin=16,
        radius_small=0,
        radius=2,
    ),
    fonts=Fonts(title="Barlow Condensed", body="Barlow"),
)

# A retro channel ident: deep teal, butter yellow, big rounded shapes.
IDENT = Theme(
    key="ident",
    name="Ident",
    palette=Palette(
        background="#0B3B3C",
        rail="#072C2E",
        card="#134B4B",
        selected="#1D5E5D",
        outline="#33716F",
        text="#FFF6DF",
        quiet_text="#BCD6CC",
        accent="#FFD25E",
        on_accent="#2A1E00",
        notice="#FFBFA8",
        on_notice="#3A1204",
        error="#FFC4BC",
        on_error="#3A0705",
    ),
    metrics=Metrics(
        gap_tiny=6,
        gap_small=10,
        gap=18,
        gap_large=32,
        margin=32,
        radius_small=18,
        radius=24,
    ),
    fonts=Fonts(title="Unbounded", body="Outfit"),
)

THEMES: dict[str, Theme] = {theme.key: theme for theme in (LATE_SHOW, SIGNAL, IDENT)}
DEFAULT = LATE_SHOW


def find_theme(key: str) -> Theme:
    """The theme saved in settings, or the default if this version doesn't have it."""
    return THEMES.get(key, DEFAULT)


_active = DEFAULT


def metrics() -> Metrics:
    """Spacing and corners of the theme in use. Read when a control is built."""
    return _active.metrics


def text_theme(theme: Theme) -> ft.TextTheme:
    """Text styles, used in views as ``theme_style=ft.TextThemeStyle.BODY_SMALL``.

    The colour is explicit because a style without one is drawn in black.
    """
    fonts, colour = theme.fonts, theme.palette.text

    def title(size: int) -> ft.TextStyle:
        return ft.TextStyle(font_family=fonts.title, size=size, height=1.1, color=colour)

    def body(size: int, weight: ft.FontWeight = ft.FontWeight.W_400) -> ft.TextStyle:
        return ft.TextStyle(
            font_family=fonts.body, size=size, weight=weight, letter_spacing=0, color=colour
        )

    semi = ft.FontWeight.W_600
    return ft.TextTheme(
        display_large=title(64),  # the title on a detail page
        display_medium=title(48),
        display_small=title(40),
        headline_large=title(36),  # the name of a section
        headline_medium=title(30),
        headline_small=title(26),  # the title of a dialog
        title_large=body(20, semi),
        title_medium=body(16, semi),
        title_small=body(14, semi),
        body_large=body(16),
        body_medium=body(15),
        body_small=body(13),
        label_large=body(15, semi),
        label_medium=body(13, semi),
        label_small=body(12, semi),
    )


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
    """Style the whole app. Safe to call again later with another theme."""
    global _active
    _active = theme
    page.fonts = dict(FONT_FILES)
    page.theme_mode = ft.ThemeMode.DARK
    page.dark_theme = ft.Theme(
        color_scheme=color_scheme(theme.palette),
        scaffold_bgcolor=theme.palette.background,
        font_family=theme.fonts.body,
        text_theme=text_theme(theme),
        # Where a remote's focus is must be easy to see from the sofa.
        focus_color=ft.Colors.with_opacity(0.4, theme.palette.accent),
        hover_color=ft.Colors.with_opacity(0.15, theme.palette.accent),
        list_tile_theme=ft.ListTileTheme(
            shape=ft.RoundedRectangleBorder(radius=theme.metrics.radius),
            # Roles named inside a theme resolve to Flutter's own defaults, so use the palette.
            text_color=theme.palette.quiet_text,
            icon_color=theme.palette.quiet_text,
            selected_color=theme.palette.text,
            selected_tile_color=theme.palette.selected,
            min_height=48,
        ),
    )
