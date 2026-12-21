"""The app icon that `flet build` bundles exists and matches the theme."""

from __future__ import annotations

import struct
import tomllib
from pathlib import Path

from iptv_app.theme import LATE_SHOW

ROOT = Path(__file__).resolve().parent.parent


def test_icon_and_splash_exist() -> None:
    for name in ("icon.png", "splash.png"):
        header = (ROOT / "src" / "assets" / name).read_bytes()[:24]
        assert header[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", header[16:24]) == (1024, 1024)


def test_splash_colour_is_the_theme_background() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    splash = config["tool"]["flet"]["splash"]
    assert splash["color"].lower() == LATE_SHOW.palette.background.lower()
