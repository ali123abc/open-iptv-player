"""Movies or Series: categories on the left, a poster grid on the right, search on top."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.live_browser import FAVOURITES
from iptv_app.theme import metrics
from iptv_app.vod_browser import NOUN, VodBrowser
from iptv_core.models import Movie, Series

SEARCH_DELAY = 0.25  # seconds of quiet typing before searching
POSTER_WIDTH = 150


def _poster(item: Movie | Series) -> ft.Control:
    src = item.stream_icon if isinstance(item, Movie) else item.cover
    icon = ft.Icons.MOVIE if isinstance(item, Movie) else ft.Icons.TV
    placeholder = ft.Container(
        ft.Icon(icon, size=48, color=ft.Colors.ON_SURFACE_VARIANT),
        alignment=ft.Alignment.CENTER,
        bgcolor=ft.Colors.SURFACE_CONTAINER,
        expand=True,
    )
    if not src:
        return placeholder
    return ft.Image(src=src, fit=ft.BoxFit.COVER, expand=True, error_content=placeholder)


class VodView(ft.Container):
    def __init__(
        self,
        browser: VodBrowser,
        on_open: Callable[[Movie | Series], Awaitable[None]],
        on_category_opened: Callable[[str], Awaitable[None]],
        start_category: str | None = None,
    ) -> None:
        self.browser = browser
        self.on_open = on_open
        self.on_category_opened = on_category_opened
        self.start_category = start_category
        self.noun = NOUN[browser.kind]
        self._search_task: asyncio.Task[None] | None = None
        self._started = False
        self._sync_task: asyncio.Task[None] | None = None

        self.categories = ft.ListView(item_extent=48, expand=True)
        self.grid = ft.GridView(
            max_extent=POSTER_WIDTH + 20,
            child_aspect_ratio=0.62,
            spacing=metrics().gap,
            run_spacing=metrics().gap,
            expand=True,
        )
        self.message = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.hidden = ft.Text(
            color=ft.Colors.ON_SURFACE_VARIANT, theme_style=ft.TextThemeStyle.BODY_SMALL
        )
        self.progress = ft.ProgressBar(visible=False)
        self.search_box = ft.TextField(
            hint_text=f"Search {self.noun}",
            prefix_icon=ft.Icons.SEARCH,
            dense=True,
            expand=True,
            on_change=self._on_search_change,
        )
        header = ft.Row(
            [
                ft.Text(self.noun.capitalize(), theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                self.search_box,
                ft.IconButton(
                    ft.Icons.REFRESH, tooltip=f"Update {self.noun}", on_click=self._refresh
                ),
            ],
            spacing=metrics().gap,
        )
        body = ft.Row(
            [
                ft.Container(ft.Column([self.categories, self.hidden]), width=280),
                ft.VerticalDivider(width=1),
                ft.Column([self.message, self.grid], expand=True),
            ],
            expand=True,
        )
        super().__init__(
            content=ft.Column([header, self.progress, body], expand=True),
            padding=metrics().margin,
            expand=True,
        )

    # ---- Lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        """Show the saved list at once, then update it in the background if it is old."""
        if self._started:
            return
        self._started = True
        await self.browser.load_categories()
        await self._show_categories()
        self._sync_task = asyncio.create_task(self._sync(force=False))

    def close(self) -> None:
        """Stop background work, e.g. on sign-out, before the client is closed."""
        for task in (self._sync_task, self._search_task):
            if task:
                task.cancel()

    async def _sync(self, force: bool) -> None:
        """Runs as ``_sync_task``; Refresh does nothing while one is running."""
        try:
            await self._sync_once(force)
        finally:
            self.progress.visible = False
            self._redraw()

    async def _sync_once(self, force: bool) -> None:
        self.progress.visible = True
        busy = "Updating" if self.browser.categories else "Loading"
        self.message.value = f"{busy} {self.noun}… large lists can take a minute."
        self._redraw()
        error = await self.browser.refresh_if_stale(force=force)
        self.progress.visible = False
        self.message.value = error or ""
        if self.browser.category_id is not None and not self.search_box.value:
            await self._open(self.browser.category_id)  # show the updated titles
        await self._show_categories()

    async def _show_categories(self) -> None:
        cats = self.browser.categories
        if self.browser.category_id is None and cats:
            ids = {c.category_id for c in self.browser.sidebar()}
            first = self.start_category if self.start_category in ids else cats[0].category_id
            await self._open(first)
        self.categories.controls = [
            ft.ListTile(
                leading=ft.Icon(ft.Icons.STAR, size=18) if c.category_id == FAVOURITES else None,
                title=ft.Text(c.category_name, no_wrap=True),
                dense=True,
                selected=c.category_id == self.browser.category_id,
                on_click=self._category_clicked(c.category_id),
            )
            for c in self.browser.sidebar()
        ]
        n = self.browser.hidden_categories
        self.hidden.value = f"{n} other-language categories hidden (Settings)" if n else ""
        if not cats and not self.message.value and not self.progress.visible:
            self.message.value = f"This account has no {self.noun}."
        self._redraw()

    def _redraw(self) -> None:
        """Update if on screen; a hidden section is drawn from its state when shown."""
        with contextlib.suppress(RuntimeError):
            self.update()

    # ---- Events ---------------------------------------------------------------------

    def _category_clicked(
        self, category_id: str
    ) -> Callable[[ft.Event[ft.ListTile]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.ListTile]) -> None:
            if self._search_task:
                self._search_task.cancel()
            self.search_box.value = ""
            await self._open(category_id)
            for tile, cat in zip(self.categories.controls, self.browser.sidebar(), strict=True):
                if isinstance(tile, ft.ListTile):
                    tile.selected = cat.category_id == category_id
            self._redraw()
            await self.on_category_opened(category_id)

        return handler

    async def _open(self, category_id: str) -> None:
        await self.browser.open_category(category_id)
        self._show_items()

    def _show_items(self) -> None:
        tiles: list[ft.Control] = [self._tile(i) for i in self.browser.items]
        if self.browser.has_more:
            tiles.append(ft.TextButton("Show more", on_click=self._more))
        self.grid.controls = tiles
        none = f"No {self.noun} match."
        empty = f"No favourite {self.noun} yet. Open one and click its star to add it here."
        if self.search_box.value and not self.browser.items:
            self.message.value = none
        elif self.browser.category_id == FAVOURITES and not self.browser.items:
            self.message.value = empty
        elif self.message.value in (none, empty):
            self.message.value = ""

    async def favourites_changed(self) -> None:
        """Redraw an open Favourites list after a star changed on a detail page."""
        if self.browser.category_id == FAVOURITES and not self.browser.searching:
            await self._open(FAVOURITES)
            self._redraw()

    def _tile(self, item: Movie | Series) -> ft.Control:
        async def open_item(_: ft.Event[ft.Container]) -> None:
            await self.on_open(item)

        return ft.Container(
            ft.Column(
                [
                    _poster(item),
                    ft.Text(item.name, max_lines=2, theme_style=ft.TextThemeStyle.BODY_SMALL),
                ],
                spacing=metrics().gap_tiny,
            ),
            on_click=open_item,
            ink=True,
            border_radius=metrics().radius_small,
            tooltip=item.name,
        )

    async def _more(self, _: ft.Event[ft.TextButton]) -> None:
        await self.browser.load_more()
        self._show_items()
        self._redraw()

    async def _refresh(self, _: ft.Event[ft.IconButton]) -> None:
        if self._sync_task and not self._sync_task.done():
            return  # already updating
        self._sync_task = asyncio.create_task(self._sync(force=True))

    async def _on_search_change(self, _: ft.Event[ft.TextField]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self._search_task = asyncio.create_task(self._search_later(self.search_box.value or ""))

    async def _search_later(self, text: str) -> None:
        await asyncio.sleep(SEARCH_DELAY)
        await self.browser.search(text)
        self._show_items()
        self._redraw()
