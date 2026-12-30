"""The Settings screen: the look of the app, update notices and signing out."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Mapping

import flet as ft

from iptv_app.theme import THEMES, metrics
from iptv_core.languages import DEFAULT, LANGUAGES, OFF

KIND_LABELS = {"live": "Live TV", "movie": "Movies", "series": "Series"}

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
        audio_language: str = DEFAULT,
        subtitle_language: str = DEFAULT,
        on_languages: Callable[[str, str], Awaitable[None]] | None = None,
        hidden: Mapping[str, Mapping[str, str]] | None = None,
        on_show_category: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        self.on_languages = on_languages
        self.hidden = hidden if hidden is not None else {}
        self.on_show_category = on_show_category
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
        self.hidden_list = ft.Column(spacing=metrics().gap_tiny)
        self.show_hidden()
        languages = [(k, name) for k, (name, _) in LANGUAGES.items()]
        self.audio = ft.Dropdown(
            label="Audio language",
            value=audio_language,
            options=[ft.DropdownOption(key=DEFAULT, text="Player's choice")]
            + [ft.DropdownOption(key=k, text=n) for k, n in languages],
            on_select=self._languages_changed,
            width=260,
        )
        self.subtitles = ft.Dropdown(
            label="Subtitle language",
            value=subtitle_language,
            options=[
                ft.DropdownOption(key=DEFAULT, text="Player's choice"),
                ft.DropdownOption(key=OFF, text="No subtitles"),
            ]
            + [ft.DropdownOption(key=k, text=n) for k, n in languages],
            on_select=self._languages_changed,
            width=260,
        )
        self.sign_out = ft.OutlinedButton(
            "Sign out", icon=ft.Icons.LOGOUT, on_click=self._sign_out_clicked
        )
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Settings", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    self._section("Theme", self.themes),
                    self._section(
                        "Playback", ft.Column([self.autoplay, self.audio, self.subtitles])
                    ),
                    self._section("Hidden categories", self.hidden_list),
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

    def show_hidden(self) -> None:
        """List the categories hidden from Live TV, Movies and Series, each with Show."""
        rows: list[ft.Control] = []
        for kind, label in KIND_LABELS.items():
            for category_id, name in self.hidden.get(kind, {}).items():
                rows.append(
                    ft.Row(
                        [
                            ft.Text(f"{label}: {name}", expand=True),
                            ft.TextButton("Show", on_click=self._show_clicked(kind, category_id)),
                        ]
                    )
                )
        self.hidden_list.controls = rows or [
            ft.Text(
                "None. Use the eye button next to a category to hide it.",
                color=ft.Colors.ON_SURFACE_VARIANT,
            )
        ]

    def _show_clicked(
        self, kind: str, category_id: str
    ) -> Callable[[ft.Event[ft.TextButton]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.TextButton]) -> None:
            if self.on_show_category:
                await self.on_show_category(kind, category_id)
            self.show_hidden()
            with contextlib.suppress(RuntimeError):  # off screen until first shown
                self.hidden_list.update()

        return handler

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

    async def _languages_changed(self, _: ft.Event[ft.Dropdown]) -> None:
        if self.on_languages is not None:
            await self.on_languages(self.audio.value or DEFAULT, self.subtitles.value or DEFAULT)

    async def _autoplay(self, _: ft.Event[ft.Switch]) -> None:
        await self.on_autoplay(bool(self.autoplay.value))

    async def _sign_out_clicked(self, _: ft.Event[ft.OutlinedButton]) -> None:
        await self.on_sign_out()
