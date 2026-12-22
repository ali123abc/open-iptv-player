"""The Settings screen: the look of the app, update notices and signing out."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.theme import THEMES, metrics


class SettingsView(ft.Container):
    def __init__(
        self,
        theme_key: str,
        check_updates: bool,
        on_theme: Callable[[str], Awaitable[None]],
        on_check_updates: Callable[[bool], Awaitable[None]],
        on_sign_out: Callable[[], Awaitable[None]],
    ) -> None:
        self.on_theme = on_theme
        self.on_check_updates = on_check_updates
        self.on_sign_out = on_sign_out
        self.themes = ft.RadioGroup(
            value=theme_key,
            on_change=self._theme_changed,
            content=ft.Column(
                [ft.Radio(value=t.key, label=t.name) for t in THEMES.values()],
                spacing=metrics().gap_tiny,
            ),
        )
        self.updates = ft.Switch(
            label="Tell me when a new version is out", value=check_updates, on_change=self._updates
        )
        self.sign_out = ft.OutlinedButton(
            "Sign out", icon=ft.Icons.LOGOUT, on_click=self._sign_out_clicked
        )
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Settings", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    self._section("Theme", self.themes),
                    self._section("Updates", self.updates),
                    self._section("Account", self.sign_out),
                ],
                spacing=metrics().gap_large,
                scroll=ft.ScrollMode.AUTO,
            ),
            padding=metrics().margin,
            expand=True,
        )

    @staticmethod
    def _section(title: str, control: ft.Control) -> ft.Control:
        return ft.Column(
            [
                ft.Text(
                    title,
                    theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                ),
                control,
            ],
            spacing=metrics().gap_small,
        )

    async def _theme_changed(self, e: ft.Event[ft.RadioGroup]) -> None:
        if self.themes.value:
            await self.on_theme(self.themes.value)

    async def _updates(self, _: ft.Event[ft.Switch]) -> None:
        await self.on_check_updates(bool(self.updates.value))

    async def _sign_out_clicked(self, _: ft.Event[ft.OutlinedButton]) -> None:
        await self.on_sign_out()
