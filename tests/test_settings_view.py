"""The Settings screen off-screen: it lists every theme and reports changes."""

from __future__ import annotations

from typing import Any, cast

import flet as ft

from iptv_app.theme import DEFAULT, THEMES
from iptv_app.views.settings import ABOUT, SettingsView


class Calls:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def theme(self, key: str) -> None:
        self.events.append(("theme", key))

    async def updates(self, enabled: bool) -> None:
        self.events.append(("updates", enabled))

    async def autoplay(self, enabled: bool) -> None:
        self.events.append(("autoplay", enabled))

    async def sign_out(self) -> None:
        self.events.append("sign_out")


def make(
    calls: Calls, theme: str = DEFAULT.key, updates: bool = True, autoplay: bool = True
) -> SettingsView:
    return SettingsView(
        theme, updates, autoplay, calls.theme, calls.updates, calls.autoplay, calls.sign_out
    )


def test_every_registered_theme_is_offered_by_name() -> None:
    view = make(Calls(), theme="signal")
    radios = cast(ft.Column, view.themes.content).controls
    assert [(r.value, r.label) for r in cast(list[ft.Radio], radios)] == [
        (t.key, t.name) for t in THEMES.values()
    ]
    assert {"late_show", "signal", "ident"} <= set(THEMES)
    assert view.themes.value == "signal"


async def test_choosing_a_theme_reports_its_key() -> None:
    calls = Calls()
    view = make(calls)
    view.themes.value = "ident"
    await cast(Any, view.themes.on_change)(None)
    assert calls.events == [("theme", "ident")]


async def test_update_switch_and_sign_out() -> None:
    calls = Calls()
    view = make(calls, updates=True)
    view.updates.value = False
    await cast(Any, view.updates.on_change)(None)
    await cast(Any, view.sign_out.on_click)(None)
    assert calls.events == [("updates", False), "sign_out"]


async def test_autoplay_switch_reports_and_the_about_text_is_shown() -> None:
    calls = Calls()
    view = make(calls, autoplay=True)
    assert view.autoplay.value is True
    view.autoplay.value = False
    await cast(Any, view.autoplay.on_change)(None)
    assert calls.events == [("autoplay", False)]
    shown = [c.value for c in _texts(view) if isinstance(c.value, str)]
    assert ABOUT in shown and "not affiliated" in ABOUT and "own account" in ABOUT


def _texts(control: Any) -> list[ft.Text]:
    found: list[ft.Text] = []
    for child in (getattr(control, "content", None), *getattr(control, "controls", [])):
        if isinstance(child, ft.Text):
            found.append(child)
        elif child is not None:
            found += _texts(child)
    return found


async def test_copy_details_button_only_shows_when_wired_and_reports_the_click() -> None:
    calls = Calls()
    assert make(calls).copy_details.visible is False
    clicked: list[str] = []

    async def copy() -> None:
        clicked.append("copied")

    view = SettingsView(
        DEFAULT.key, True, True, calls.theme, calls.updates, calls.autoplay, calls.sign_out,
        on_copy_details=copy,
    )  # fmt: skip
    assert view.copy_details.visible is True
    await cast(Any, view.copy_details.on_click)(None)
    assert clicked == ["copied"]
