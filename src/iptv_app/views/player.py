"""Full-window player for one live channel."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

import flet as ft
import flet_video as fv  # type: ignore[import-untyped]

from iptv_app.playback import friendly_error
from iptv_core.models import LiveChannel

log = logging.getLogger(__name__)


class PlayerView(ft.Container):
    """Shows one stream. ``release`` stops it and disposes the native player."""

    def __init__(
        self, channel: LiveChannel, url: str, on_back: Callable[[], Awaitable[None]]
    ) -> None:
        self.channel = channel
        self._started = time.monotonic()
        self._first_frame_logged = False
        self.error = ft.Text(color=ft.Colors.RED_300, visible=False, text_align=ft.TextAlign.CENTER)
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
                ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back to channels", on_click=back),
                ft.Text(channel.name, size=20, weight=ft.FontWeight.BOLD, expand=True),
                ft.IconButton(ft.Icons.FULLSCREEN, tooltip="Fullscreen", on_click=fullscreen),
            ]
        )
        super().__init__(
            content=ft.Column(
                [header, ft.Stack([self.video, ft.Container(self.error, padding=24)], expand=True)],
                expand=True,
            ),
            padding=8,
            expand=True,
        )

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
