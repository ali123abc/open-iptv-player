"""Live TV: categories on the left, channels on the right, search on top."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.live_browser import FAVOURITES, RECENT, LiveBrowser
from iptv_core.models import LiveChannel

ROW_HEIGHT = 56
SEARCH_DELAY = 0.25  # seconds of quiet typing before searching
NO_MATCH = "No channels match."
NO_FAVOURITES = "No favourites yet. Click the star next to a channel to add it here."
NO_RECENT = "Channels you watch will show here."


def _logo(channel: LiveChannel) -> ft.Control:
    placeholder = ft.Icon(ft.Icons.LIVE_TV, size=28, color=ft.Colors.GREY_600)
    if not channel.stream_icon:
        return ft.Container(placeholder, width=48, alignment=ft.Alignment.CENTER)
    return ft.Image(
        src=channel.stream_icon,
        width=48,
        height=40,
        fit=ft.BoxFit.CONTAIN,
        error_content=placeholder,
    )


def _own_icon(category_id: str) -> ft.Control | None:
    icons = {FAVOURITES: ft.Icons.STAR, RECENT: ft.Icons.HISTORY}
    return ft.Icon(icons[category_id], size=18) if category_id in icons else None


class LiveView(ft.Container):
    def __init__(
        self,
        browser: LiveBrowser,
        on_play: Callable[[LiveChannel], Awaitable[None]],
        on_category_opened: Callable[[str], Awaitable[None]],
        on_sign_out: Callable[[], Awaitable[None]],
        start_category: str | None = None,
    ) -> None:
        self.browser = browser
        self.on_play = on_play
        self.on_category_opened = on_category_opened
        self.start_category = start_category
        self._search_task: asyncio.Task[None] | None = None

        self.categories = ft.ListView(item_extent=48, expand=True)
        self.channels = ft.ListView(item_extent=ROW_HEIGHT, expand=True)
        self.message = ft.Text(color=ft.Colors.GREY_400)
        self.progress = ft.ProgressBar(visible=False)
        self.search_box = ft.TextField(
            hint_text="Search channels",
            prefix_icon=ft.Icons.SEARCH,
            dense=True,
            expand=True,
            on_change=self._on_search_change,
        )

        async def sign_out(_: ft.Event[ft.IconButton]) -> None:
            await on_sign_out()

        header = ft.Row(
            [
                ft.Text("Live TV", size=22, weight=ft.FontWeight.BOLD),
                self.search_box,
                ft.IconButton(ft.Icons.REFRESH, tooltip="Update channels", on_click=self._refresh),
                ft.IconButton(ft.Icons.LOGOUT, tooltip="Sign out", on_click=sign_out),
            ],
            spacing=16,
        )
        body = ft.Row(
            [
                ft.Container(self.categories, width=280),
                ft.VerticalDivider(width=1),
                ft.Column([self.message, self.channels], expand=True),
            ],
            expand=True,
        )
        super().__init__(
            content=ft.Column([header, self.progress, body], expand=True),
            padding=16,
            expand=True,
        )

    # ---- Lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        await self.browser.load_categories()
        if not self.browser.categories:
            await self._sync(force=True)
        else:
            await self._show_categories()
            await self._sync(force=False)

    async def _sync(self, force: bool) -> None:
        self.progress.visible = True
        busy = "Updating" if self.browser.categories else "Loading"
        self.message.value = f"{busy} channels…"
        self.update()
        error = await self.browser.refresh_if_stale(force=force)
        self.progress.visible = False
        self.message.value = error or ""
        await self._show_categories()

    async def _show_categories(self) -> None:
        cats = self.browser.categories
        if self.browser.category_id is None and cats:
            ids = {c.category_id for c in self.browser.sidebar()}
            first = self.start_category if self.start_category in ids else cats[0].category_id
            await self._open(first)
        self.categories.controls = [
            ft.ListTile(
                leading=_own_icon(c.category_id),
                title=ft.Text(c.category_name, no_wrap=True),
                dense=True,
                selected=c.category_id == self.browser.category_id,
                on_click=self._category_clicked(c.category_id),
            )
            for c in self.browser.sidebar()
        ]
        if not cats and not self.message.value:
            self.message.value = "This account has no live channels."
        self.update()

    # ---- Events ---------------------------------------------------------------------

    def _category_clicked(
        self, category_id: str
    ) -> Callable[[ft.Event[ft.ListTile]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.ListTile]) -> None:
            self.search_box.value = ""
            await self._open(category_id)
            for tile, cat in zip(self.categories.controls, self.browser.sidebar(), strict=True):
                if isinstance(tile, ft.ListTile):
                    tile.selected = cat.category_id == category_id
            self.update()
            await self.on_category_opened(category_id)

        return handler

    async def _open(self, category_id: str) -> None:
        await self.browser.open_category(category_id)
        self._show_channels()

    def _show_channels(self) -> None:
        rows: list[ft.Control] = [self._channel_row(c) for c in self.browser.channels]
        if self.browser.has_more:
            rows.append(ft.TextButton("Show more", on_click=self._more))
        self.channels.controls = rows
        hints = (NO_MATCH, NO_FAVOURITES, NO_RECENT)
        if self.search_box.value and not self.browser.channels:
            self.message.value = NO_MATCH
        elif self.browser.category_id == FAVOURITES and not self.browser.channels:
            self.message.value = NO_FAVOURITES
        elif self.browser.category_id == RECENT and not self.browser.channels:
            self.message.value = NO_RECENT
        elif self.message.value in hints:
            self.message.value = ""

    def _channel_row(self, channel: LiveChannel) -> ft.Control:
        async def play(_: ft.Event[ft.ListTile]) -> None:
            await self.browser.record_play(channel)
            self._show_channels()  # drawn from state when the list is shown again
            await self.on_play(channel)

        trailing = None
        if self.browser.favourites is not None:
            starred = channel.stream_id in self.browser.favourite_ids
            trailing = ft.IconButton(
                ft.Icons.STAR if starred else ft.Icons.STAR_BORDER,
                tooltip="Remove from favourites" if starred else "Add to favourites",
                on_click=self._star_clicked(channel),
            )
        return ft.ListTile(
            leading=_logo(channel), title=ft.Text(channel.name), trailing=trailing, on_click=play
        )

    def _star_clicked(
        self, channel: LiveChannel
    ) -> Callable[[ft.Event[ft.IconButton]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.IconButton]) -> None:
            await self.browser.toggle_favourite(channel)
            self._show_channels()
            self.update()

        return handler

    async def _more(self, _: ft.Event[ft.TextButton]) -> None:
        await self.browser.load_more()
        self._show_channels()
        self.update()

    async def _refresh(self, _: ft.Event[ft.IconButton]) -> None:
        await self._sync(force=True)

    async def _on_search_change(self, _: ft.Event[ft.TextField]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self._search_task = asyncio.create_task(self._search_later(self.search_box.value or ""))

    async def _search_later(self, text: str) -> None:
        await asyncio.sleep(SEARCH_DELAY)
        await self.browser.search(text)
        self._show_channels()
        self.update()
