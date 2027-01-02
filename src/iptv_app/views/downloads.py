"""The Downloads screen: what is saved on this device, what is coming, delete and retry."""

from __future__ import annotations

import contextlib
import logging
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

import flet as ft

from iptv_app.theme import metrics
from iptv_core.downloads import Download

log = logging.getLogger(__name__)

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


def free_bytes(folder: Path | None) -> int | None:
    """Free space on the disk that holds ``folder``, or None when it cannot be read."""
    if folder is None:
        return None
    try:
        return shutil.disk_usage(folder if folder.exists() else folder.parent).free
    except OSError:
        return None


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
        folder: Path | None = None,
    ) -> None:
        self.load, self.on_play, self.on_remove, self.on_retry = load, on_play, on_remove, on_retry
        self.folder = folder
        self._finished: list[str] = []
        self.free = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT, visible=False)
        self.delete_all = ft.OutlinedButton(
            "Delete all finished", icon=ft.Icons.DELETE_SWEEP, on_click=self._ask, visible=False
        )
        self.confirm_text = ft.Text()
        self.confirm = ft.Row(
            [
                self.confirm_text,
                ft.FilledButton("Yes, delete", on_click=self._delete_all),
                ft.OutlinedButton("Cancel", on_click=self._cancel),
            ],
            visible=False,
        )
        self.items = ft.ListView(expand=True)
        self.empty = ft.Text(EMPTY, color=ft.Colors.ON_SURFACE_VARIANT)
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Downloads", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    ft.Text(ONE_STREAM_NOTE, color=ft.Colors.ON_SURFACE_VARIANT),
                    self.free,
                    self.delete_all,
                    self.confirm,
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
        self._finished = [d.key for d in downloads if d.status == "done"]
        self.delete_all.visible = bool(self._finished) and not self.confirm.visible
        if not self._finished:
            self.confirm.visible = False
        free = free_bytes(self.folder)
        self.free.visible = free is not None
        self.free.value = f"Free space: {format_size(free)}" if free is not None else ""
        with contextlib.suppress(RuntimeError):  # not on screen
            self.update()

    async def _ask(self, _: ft.Event[ft.OutlinedButton]) -> None:
        count = len(self._finished)
        self.confirm_text.value = f"Delete {count} finished download{'s' if count != 1 else ''}?"
        self.confirm.visible, self.delete_all.visible = True, False
        self._redraw()

    async def _cancel(self, _: ft.Event[ft.OutlinedButton]) -> None:
        self.confirm.visible = False
        await self.refresh()

    async def _delete_all(self, _: ft.Event[ft.FilledButton]) -> None:
        """Remove each finished download; one failing never stops the rest."""
        self.confirm.visible = False
        for key in list(self._finished):
            try:
                await self.on_remove(key)
            except Exception as exc:  # a stuck file must not leave the others behind
                log.warning("Could not delete a download: %s", type(exc).__name__)
        await self.refresh()

    def _redraw(self) -> None:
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
