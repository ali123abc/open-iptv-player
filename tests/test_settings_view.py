"""The Settings screen off-screen: it lists every theme and reports changes."""

from __future__ import annotations

from typing import Any, cast

import flet as ft

from iptv_app.theme import DEFAULT, THEMES
from iptv_app.views.settings import SettingsView


class Calls:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def theme(self, key: str) -> None:
        self.events.append(("theme", key))

    async def updates(self, enabled: bool) -> None:
        self.events.append(("updates", enabled))

    async def sign_out(self) -> None:
        self.events.append("sign_out")


def make(calls: Calls, theme: str = DEFAULT.key, updates: bool = True) -> SettingsView:
    return SettingsView(theme, updates, calls.theme, calls.updates, calls.sign_out)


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
