"""Every registered theme is complete and readable, and views never pick their own colours."""

import re
from dataclasses import asdict, fields, replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import flet as ft
import pytest

from iptv_app.theme import (
    DEFAULT,
    FONT_FILES,
    THEMES,
    Theme,
    apply_theme,
    color_scheme,
    find_theme,
    metrics,
    text_theme,
)
from iptv_core.settings import Settings

APP = Path(__file__).parent.parent / "src" / "iptv_app"
ROLES = {f.name.upper() for f in fields(ft.ColorScheme)}
every_theme = pytest.mark.parametrize("theme", THEMES.values(), ids=lambda t: t.key)


def luminance(colour: str) -> float:
    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(int(colour[i : i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def test_contrast_matches_known_values() -> None:
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21)
    assert contrast("#777777", "#FFFFFF") == pytest.approx(4.48, abs=0.01)


@every_theme
def test_palette_is_all_hex_colours(theme: Theme) -> None:
    for name, value in asdict(theme.palette).items():
        assert re.fullmatch(r"#[0-9A-F]{6}", value), f"{name} is {value}"


@every_theme
def test_text_is_readable_on_every_surface(theme: Theme) -> None:
    p = theme.palette
    for surface in (p.background, p.rail, p.card, p.selected):
        for text in (p.text, p.quiet_text, p.accent, p.notice, p.error):
            assert contrast(text, surface) >= 4.5, f"{text} on {surface}"
    for text, fill in (
        (p.on_accent, p.accent),
        (p.on_notice, p.notice),
        (p.on_error, p.error),
    ):
        assert contrast(text, fill) >= 4.5, f"{text} on {fill}"


def test_registry_keys_match_and_unknown_names_fall_back() -> None:
    assert all(key == theme.key for key, theme in THEMES.items())
    assert find_theme(DEFAULT.key) is DEFAULT
    assert find_theme("from-a-newer-version") is DEFAULT


def test_settings_start_on_the_default_theme() -> None:
    assert Settings().theme == DEFAULT.key


@every_theme
def test_apply_theme_colours_the_page(theme: Theme) -> None:
    page = fake_page()
    apply_theme(page, theme)
    assert page.dark_theme is not None and page.fonts == FONT_FILES
    assert page.theme_mode is ft.ThemeMode.DARK
    scheme = page.dark_theme.color_scheme
    assert scheme == color_scheme(theme.palette)
    assert page.dark_theme.text_theme == text_theme(theme)
    assert page.dark_theme.font_family == theme.fonts.body
    assert page.dark_theme.focus_color and page.dark_theme.hover_color  # a remote's focus shows
    tiles = page.dark_theme.list_tile_theme
    assert tiles is not None and tiles.selected_tile_color == theme.palette.selected
    for role in ("surface", "surface_container", "primary", "tertiary", "error"):
        text = "on_surface" if role == "surface_container" else f"on_{role}"
        assert contrast(getattr(scheme, text), getattr(scheme, role)) >= 4.5, role


def test_only_the_theme_module_names_colours() -> None:
    for path in APP.rglob("*.py"):
        if path.name == "theme.py":
            continue
        source = path.read_text(encoding="utf-8")
        literals = set(re.findall(r"\bColors\.(\w+)", source))
        literals -= ROLES | {"TRANSPARENT", "with_opacity"}
        literals |= set(re.findall(r"#[0-9A-Fa-f]{3,8}\b", source))
        literals |= set(re.findall(r"color=[\"'](\w+)", source))
        assert not literals, f"{path.name} uses {sorted(literals)}; use a colour role"


def fake_page() -> ft.Page:
    return cast(ft.Page, SimpleNamespace(theme_mode=None, dark_theme=None, fonts=None))


@every_theme
def test_fonts_are_bundled_with_a_licence(theme: Theme) -> None:
    assets = APP.parent / "assets"
    for family in (theme.fonts.title, theme.fonts.body):
        font = assets / FONT_FILES[family]
        assert font.read_bytes()[:4] == b"\x00\x01\x00\x00", f"{font.name} is not a TrueType font"
        assert "Open Font License" in (font.parent / f"OFL-{family}.txt").read_text("utf-8")


@every_theme
def test_every_text_style_is_set_and_readable(theme: Theme) -> None:
    styles = text_theme(theme)
    for field in fields(ft.TextTheme):
        if field.name.startswith("_"):
            continue
        style = getattr(styles, field.name)
        assert style.size >= 12, field.name
        assert style.font_family in FONT_FILES, field.name
        assert style.color == theme.palette.text, field.name


def test_applying_another_theme_changes_the_metrics() -> None:
    other = replace(DEFAULT, metrics=replace(DEFAULT.metrics, radius=0))
    try:
        apply_theme(fake_page(), other)
        assert metrics().radius == 0
    finally:
        apply_theme(fake_page(), DEFAULT)
    assert metrics() is DEFAULT.metrics


def test_views_take_text_sizes_from_the_theme() -> None:
    for path in (APP / "views").glob("*.py"):
        for call in re.findall(r"ft\.Text\((?:[^()]|\([^()]*\))*\)", path.read_text("utf-8")):
            assert not re.search(r"\bsize=", call), f"{path.name}: {call}"
