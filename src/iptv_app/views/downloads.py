"""The Downloads screen: what is saved on this device, what is coming, delete and retry."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.theme import metrics
from iptv_core.downloads import Download

EMPTY = "Nothing downloaded yet. Open a film or an episode and choose Download."
ONE_STREAM_NOTE = "Downloads pause while you watch, because most lines allow only one stream."


def format_size(num: int) -> str:
    """``1_610_612_736`` → ``"1.5 GB"``."""
    size = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"  # unreachable; keeps the type checker content


def status_line(item: Download) -> str:
    if item.status == "done":
        return f"Saved · {format_size(item.bytes_done)}"
    if item.status == "failed":
        return item.error or "The download failed."
    progress = f"{format_size(item.bytes_done)} of {format_size(item.bytes_total)}"
    shown = progress if item.bytes_total else format_size(item.bytes_done)
    return {"queued": "Waiting", "paused": f"Paused · {shown}"}.get(
        item.status, f"Downloading · {shown}"
    )


class DownloadsView(ft.Container):
    def __init__(
        self,
        load: Callable[[], Awaitable[list[Download]]],
        on_play: Callable[[Download], Awaitable[None]],
        on_remove: Callable[[str], Awaitable[None]],
        on_retry: Callable[[str], Awaitable[None]],
    ) -> None:
        self.load, self.on_play, self.on_remove, self.on_retry = load, on_play, on_remove, on_retry
        self.items = ft.ListView(expand=True)
        self.empty = ft.Text(EMPTY, color=ft.Colors.ON_SURFACE_VARIANT)
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Downloads", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    ft.Text(ONE_STREAM_NOTE, color=ft.Colors.ON_SURFACE_VARIANT),
                    self.empty,
                    self.items,
                ],
                expand=True,
                spacing=metrics().gap,
            ),
            padding=metrics().margin,
            expand=True,
        )

    async def start(self) -> None:
        await self.refresh()

    async def refresh(self) -> None:
        downloads = await self.load()
        self.items.controls = [self._row(d) for d in downloads]
        self.empty.visible = not downloads
        with contextlib.suppress(RuntimeError):  # not on screen
            self.update()

    def _row(self, item: Download) -> ft.Control:
        async def play(_: ft.Event[ft.ListTile]) -> None:
            if item.status == "done":
                await self.on_play(item)

        async def remove(_: ft.Event[ft.IconButton]) -> None:
            await self.on_remove(item.key)
            await self.refresh()

        async def retry(_: ft.Event[ft.IconButton]) -> None:
            await self.on_retry(item.key)

        buttons: list[ft.Control] = []
        if item.status == "failed":
            buttons.append(ft.IconButton(ft.Icons.REFRESH, tooltip="Try again", on_click=retry))
        buttons.append(
            ft.IconButton(
                ft.Icons.DELETE_OUTLINE,
                tooltip="Delete" if item.status == "done" else "Cancel and delete",
                on_click=remove,
            )
        )
        subtitle: list[ft.Control] = [ft.Text(status_line(item))]
        if item.status in ("downloading", "paused") and item.bytes_total:
            subtitle.append(ft.ProgressBar(value=item.fraction))
        return ft.ListTile(
            leading=ft.Icon(
                ft.Icons.PLAY_CIRCLE_OUTLINE if item.status == "done" else ft.Icons.DOWNLOAD
            ),
            title=ft.Text(item.title, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS),
            subtitle=ft.Column(subtitle, spacing=metrics().gap_tiny, tight=True),
            trailing=ft.Row(buttons, tight=True),
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            margin=ft.Margin.only(bottom=metrics().gap_small),
            on_click=play,
        )
