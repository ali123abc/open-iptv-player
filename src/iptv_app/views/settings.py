"""The Settings screen: the look of the app, update notices and signing out."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.theme import THEMES, metrics

ABOUT = (
    "Open IPTV Player is a media player. It supplies, hosts and recommends no channels, "
    "films or providers, and plays only what your own account serves. You are responsible "
    "for having the right to watch what your provider streams, where you live. It is not "
    "affiliated with any provider, broadcaster, rights holder or Xtream Codes, and is "
    "provided as is, without warranty."
)


class SettingsView(ft.Container):
    def __init__(
        self,
        theme_key: str,
        check_updates: bool,
        autoplay_next: bool,
        on_theme: Callable[[str], Awaitable[None]],
        on_check_updates: Callable[[bool], Awaitable[None]],
        on_autoplay: Callable[[bool], Awaitable[None]],
        on_sign_out: Callable[[], Awaitable[None]],
        has_scores_key: bool = False,
        on_scores_key: Callable[[str], Awaitable[None]] | None = None,
        on_scores_check: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        self.on_scores_key = on_scores_key
        self.on_scores_check = on_scores_check
        self.on_theme = on_theme
        self.on_check_updates = on_check_updates
        self.on_autoplay = on_autoplay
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
        self.autoplay = ft.Switch(
            label="Play the next episode automatically",
            value=autoplay_next,
            on_change=self._autoplay,
        )
        self.sign_out = ft.OutlinedButton(
            "Sign out", icon=ft.Icons.LOGOUT, on_click=self._sign_out_clicked
        )
        self.scores_key = ft.TextField(
            label="football-data.org key" + (" (saved)" if has_scores_key else ""),
            password=True,
            can_reveal_password=True,
            dense=True,
            width=360,
        )
        self.scores_result = ft.Text("", selectable=True, color=ft.Colors.ON_SURFACE_VARIANT)
        self.scores_row = ft.Column(
            [
                ft.Text(
                    "Free key from football-data.org: fixtures, delayed scores, tables and "
                    "badges. Leave empty to turn it off."
                ),
                ft.Row(
                    [
                        self.scores_key,
                        ft.FilledButton("Save", on_click=self._scores_save),
                        ft.OutlinedButton("Test it", on_click=self._scores_test),
                    ]
                ),
                self.scores_result,
            ],
            spacing=metrics().gap_small,
        )
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Settings", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    self._section("Theme", self.themes),
                    self._section("Playback", self.autoplay),
                    self._section("Sports scores", self.scores_row),
                    self._section("Updates", self.updates),
                    self._section("Account", self.sign_out),
                    self._section("About", ft.Text(ABOUT, selectable=True)),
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

    async def _scores_save(self, _: ft.Event[ft.FilledButton]) -> None:
        if self.on_scores_key is None:
            return
        await self.on_scores_key(self.scores_key.value or "")
        self.scores_key.value = ""
        self.scores_result.value = "Saved. Press Test it to see what comes through."
        self.update()

    async def _scores_test(self, _: ft.Event[ft.OutlinedButton]) -> None:
        if self.on_scores_check is None:
            return
        self.scores_result.value = "Checking…"
        self.update()
        self.scores_result.value = await self.on_scores_check()
        self.update()

    async def _autoplay(self, _: ft.Event[ft.Switch]) -> None:
        await self.on_autoplay(bool(self.autoplay.value))

    async def _sign_out_clicked(self, _: ft.Event[ft.OutlinedButton]) -> None:
        await self.on_sign_out()
