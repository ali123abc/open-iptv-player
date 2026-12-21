"""Full-window player for one channel, movie or episode."""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Awaitable, Callable

import flet as ft
import flet_video as fv  # type: ignore[import-untyped]

from iptv_app.playback import friendly_error
from iptv_app.theme import metrics

log = logging.getLogger(__name__)


class PlayerView(ft.Container):
    """Shows one stream. ``release`` stops it and disposes the native player."""

    def __init__(self, title: str, url: str, on_back: Callable[[], Awaitable[None]]) -> None:
        self.title = title
        self._started = time.monotonic()
        self._first_frame_logged = False
        self.error = ft.Text(color=ft.Colors.ERROR, visible=False, text_align=ft.TextAlign.CENTER)
        self.guide = ft.Text(
            color=ft.Colors.ON_SURFACE_VARIANT,
            theme_style=ft.TextThemeStyle.BODY_SMALL,
            visible=False,
            no_wrap=True,
        )
        self.video = fv.Video(
            playlist=[fv.VideoMedia(url)],
            autoplay=True,
            expand=True,
            title="Open IPTV Player",
            on_error=self._on_error,
            on_load=self._on_load,
            on_position_change=self._on_position,
        )

        async def back(_: ft.Event[ft.IconButton]) -> None:
            await on_back()

        async def fullscreen(_: ft.Event[ft.IconButton]) -> None:
            self.video.fullscreen = not self.video.fullscreen
            self.video.update()

        header = ft.Row(
            [
                ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back", on_click=back),
                ft.Column(
                    [ft.Text(title, theme_style=ft.TextThemeStyle.TITLE_LARGE), self.guide],
                    spacing=0,
                    expand=True,
                ),
                ft.IconButton(ft.Icons.FULLSCREEN, tooltip="Fullscreen", on_click=fullscreen),
            ]
        )
        super().__init__(
            content=ft.Column(
                [
                    header,
                    ft.Stack(
                        [self.video, ft.Container(self.error, padding=metrics().gap_large)],
                        expand=True,
                    ),
                ],
                expand=True,
            ),
            padding=metrics().gap_small,
            expand=True,
        )

    def show_guide(self, line: str) -> None:
        """Now and next under the title; an empty line hides it."""
        self.guide.value = line
        self.guide.visible = bool(line)
        with contextlib.suppress(RuntimeError):  # not on screen
            self.guide.update()

    async def release(self) -> None:
        """Stop playback and drop the native player so the server connection closes."""
        try:
            await self.video.stop()
        finally:
            self.video.playlist = []
            self.content = None
            if self.page:
                self.update()

    def _on_error(self, e: ft.Event[fv.Video]) -> None:
        self.error.value = friendly_error(str(e.data) if e.data is not None else None)
        self.error.visible = True
        self.error.update()

    def _on_load(self, _: ft.Event[fv.Video]) -> None:
        log.info("Player ready after %.2fs", time.monotonic() - self._started)

    def _on_position(self, _: ft.Event[fv.Video]) -> None:
        if not self._first_frame_logged:
            self._first_frame_logged = True
            log.info("Channel playing after %.2fs", time.monotonic() - self._started)
