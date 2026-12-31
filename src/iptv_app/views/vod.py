"""Movies or Series: categories on the left, a poster grid on the right, search on top."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.live_browser import FAVOURITES, RECENT
from iptv_app.movies_home import MoviesHome
from iptv_app.theme import metrics
from iptv_app.views.movies_home import HomePane
from iptv_app.views.parts import (
    CATEGORY_HEIGHT,
    CATEGORY_WIDTH,
    category_tile,
    do_nothing,
    search_field,
    section_header,
    skeleton_tiles,
    sync_progress_fraction,
    sync_progress_text,
    try_again_button,
)
from iptv_app.views.parts import poster as _poster
from iptv_app.vod_browser import CONTINUE, HOME, NOUN, VodBrowser
from iptv_core.cache import SyncProgress
from iptv_core.downloads import Download
from iptv_core.models import Movie, Series

SEARCH_DELAY = 0.25  # seconds of quiet typing before searching
TILE_WIDTH = 204  # at most; the grid fits as many as it can
TILE_RATIO = 0.6  # width / height: a 2:3 poster, its title and the padding

NOTHING_YET = "Nothing watched yet. Play a title and it will show here."
NOTHING_STARTED = "Nothing to continue. Start a title and stop part way to see it here."
OWN_ICONS = {
    HOME: ft.Icons.HOME_OUTLINED,
    CONTINUE: ft.Icons.PLAY_CIRCLE_OUTLINE,
    FAVOURITES: ft.Icons.STAR,
    RECENT: ft.Icons.HISTORY,
}


class VodView(ft.Container):
    def __init__(
        self,
        browser: VodBrowser,
        on_open: Callable[[Movie | Series], Awaitable[None]],
        on_category_opened: Callable[[str], Awaitable[None]],
        start_category: str | None = None,
        on_resume: Callable[[Movie | Series], Awaitable[None]] | None = None,
        on_categories_hidden: Callable[[], Awaitable[None]] | None = None,
        home: MoviesHome | None = None,
        list_downloads: Callable[[], Awaitable[list[Download]]] | None = None,
        play_download: Callable[[Download], Awaitable[None]] | None = None,
        show_downloads: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.browser = browser
        self.on_categories_hidden = on_categories_hidden or do_nothing
        self.on_open = on_open
        self.on_resume = on_resume or on_open
        self.on_category_opened = on_category_opened
        self.start_category = start_category
        self.noun = NOUN[browser.kind]
        self._search_task: asyncio.Task[None] | None = None
        self._started = False
        self._sync_task: asyncio.Task[None] | None = None
        self._home_task: asyncio.Task[None] | None = None
        self.home = home
        self.list_downloads = list_downloads
        self.home_pane = HomePane(
            self._open_movie,
            self._play_movie,
            self._select,
            show_downloads,
            play_download,
        )
        self.home_pane.visible = False
        browser.home = home is not None

        self.categories = ft.ListView(item_extent=CATEGORY_HEIGHT, expand=True)
        self.grid = ft.GridView(
            max_extent=TILE_WIDTH,
            child_aspect_ratio=TILE_RATIO,
            spacing=metrics().gap_small,
            run_spacing=metrics().gap_small,
            expand=True,
        )
        self.message = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.hidden = ft.Text(
            color=ft.Colors.ON_SURFACE_VARIANT, theme_style=ft.TextThemeStyle.BODY_SMALL
        )
        self.progress = ft.ProgressBar(visible=False)
        self.retry = try_again_button(self._refresh)
        self.clear = ft.TextButton("Clear search", visible=False, on_click=self._clear_search)
        self.search_box = search_field(f"Search {self.noun}", self._on_search_change)
        header = section_header(
            self.noun.capitalize(),
            self.search_box,
            [
                ft.IconButton(
                    ft.Icons.REFRESH, tooltip=f"Update {self.noun}", on_click=self._refresh
                )
            ],
        )
        body = ft.Row(
            [
                ft.Container(ft.Column([self.categories, self.hidden]), width=CATEGORY_WIDTH),
                ft.Column(
                    [self.message, self.retry, self.clear, self.grid, self.home_pane], expand=True
                ),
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
        for task in (self._sync_task, self._search_task, self._home_task):
            if task:
                task.cancel()
        self.home_pane.close()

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
        self.retry.visible = False
        if not self.browser.categories:
            self.grid.controls = skeleton_tiles()
        self._redraw()
        first_load = not self.browser.categories
        self.progress.value = None

        def on_progress(p: SyncProgress) -> None:
            if not first_load:
                return
            self.progress.value = sync_progress_fraction(p)
            self.message.value = sync_progress_text(self.noun, p)
            self._redraw()

        error = await self.browser.refresh_if_stale(force=force, on_progress=on_progress)
        self.progress.visible = False
        self.message.value = error or ""
        self.retry.visible = bool(error)
        if error and not self.browser.categories:
            self.grid.controls = []
        if self.browser.category_id is not None and not self.search_box.value:
            await self._open(self.browser.category_id)  # show the updated titles
        await self._show_categories()

    async def _show_categories(self) -> None:
        cats = self.browser.categories
        if self.browser.category_id is None and cats:
            shown = self.browser.sidebar()
            ids = {c.category_id for c in shown}
            real = [c for c in shown if c.category_id in {k.category_id for k in cats}]
            pool = shown if self.home else real
            if pool:
                first = self.start_category if self.start_category in ids else pool[0].category_id
                await self._open(first)
            else:
                self.grid.controls = []  # everything is hidden: don't leave a stale list
        self.categories.controls = [
            category_tile(
                c.category_name,
                c.category_id == self.browser.category_id,
                self._category_clicked(c.category_id),
                OWN_ICONS.get(c.category_id),
                None if c.category_id in OWN_ICONS else self._hide_clicked(c.category_id),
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

    def _hide_clicked(
        self, category_id: str
    ) -> Callable[[ft.Event[ft.IconButton]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.IconButton]) -> None:
            self.browser.hide(category_id)
            await self.on_categories_hidden()
            if self.browser.category_id == category_id:
                self.browser.category_id = None  # open the first one left
            await self.refresh_categories()

        return handler

    async def refresh_categories(self) -> None:
        """Redraw the category list, e.g. after Settings brought hidden ones back."""
        if self._started:
            await self._show_categories()

    def _category_clicked(
        self, category_id: str
    ) -> Callable[[ft.Event[ft.ListTile]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.ListTile]) -> None:
            await self._select(category_id)

        return handler

    async def _select(self, category_id: str) -> None:
        if self._search_task:
            self._search_task.cancel()
        self.search_box.value = ""
        await self._open(category_id)
        for tile, cat in zip(self.categories.controls, self.browser.sidebar(), strict=True):
            if isinstance(tile, ft.ListTile):
                tile.selected = cat.category_id == category_id
        self._redraw()
        await self.on_category_opened(category_id)

    async def _open_movie(self, movie: Movie) -> None:
        await self.on_open(movie)

    async def _play_movie(self, movie: Movie) -> None:
        await self.on_resume(movie)

    def _start_home(self) -> None:
        if self.home is None or (self._home_task and not self._home_task.done()):
            return
        self._home_task = asyncio.create_task(self._load_home(self.home))

    async def _load_home(self, home: MoviesHome) -> None:
        """Rows first (local, quick), then the banner, whose artwork needs the server."""
        self.home_pane.set_rows(await home.rows())
        adult = set(self.browser.adult_categories)
        ids = (c.category_id for c in self.browser.categories if c.category_id not in adult)
        first = next(ids, None)
        self.home_pane.set_actions(first, self.browser.favourites is not None)
        if self.list_downloads is not None:
            self.home_pane.set_downloads(await self.list_downloads())
        self._redraw()
        self.home_pane.set_banners(await home.banners())
        self._redraw()

    async def _open(self, category_id: str) -> None:
        await self.browser.open_category(category_id)
        self._show_items()

    def _show_items(self) -> None:
        at_home = self.browser.category_id == HOME and not self.browser.searching
        self.grid.visible = not at_home
        self.home_pane.visible = at_home
        if at_home:
            self.grid.controls = []
            self._start_home()
            return
        tiles: list[ft.Control] = [self._tile(i) for i in self.browser.items]
        if self.browser.has_more:
            tiles.append(ft.TextButton("Show more", on_click=self._more))
        self.grid.controls = tiles
        self.clear.visible = bool(self.search_box.value) and not self.browser.items
        none = f"No {self.noun} match."

        empty = f"No favourite {self.noun} yet. Open one and click its star to add it here."
        if self.search_box.value and not self.browser.items:
            self.message.value = none
        elif self.browser.category_id == FAVOURITES and not self.browser.items:
            self.message.value = empty
        elif self.browser.category_id == RECENT and not self.browser.items:
            self.message.value = NOTHING_YET
        elif self.browser.category_id == CONTINUE and not self.browser.items:
            self.message.value = NOTHING_STARTED
        elif self.message.value in (none, empty, NOTHING_YET, NOTHING_STARTED):
            self.message.value = ""

    async def favourites_changed(self) -> None:
        """Redraw an open Favourites or Continue watching list after the detail page changed it."""
        shown = self.browser.category_id
        if shown in (FAVOURITES, CONTINUE) and not self.browser.searching:
            await self._open(shown)  # also Continue watching, after something was played
            self._redraw()

    def _tile(self, item: Movie | Series) -> ft.Control:
        continuing = self.browser.category_id == CONTINUE and not self.browser.searching

        async def open_item(_: ft.Event[ft.Container]) -> None:
            await (self.on_resume if continuing else self.on_open)(item)

        lines: list[ft.Control] = [_poster(item)]
        if continuing:
            fraction = self.browser.fractions.get(
                item.series_id if isinstance(item, Series) else item.stream_id
            )
            if fraction is not None:
                lines.append(
                    ft.ProgressBar(
                        value=fraction,
                        color=ft.Colors.PRIMARY,
                        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                    )
                )
        lines += [
            ft.Text(
                item.name,
                theme_style=ft.TextThemeStyle.TITLE_SMALL,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        note = self.browser.notes.get(item.series_id if isinstance(item, Series) else 0)
        if note and self.browser.category_id in (RECENT, CONTINUE):
            lines.append(
                ft.Text(
                    note,
                    theme_style=ft.TextThemeStyle.BODY_SMALL,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                    no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )
        tile = ft.Container(
            ft.Column(lines, spacing=metrics().gap_small),
            on_click=open_item,
            ink=True,  # the highlight for hover and keyboard focus shows around the poster
            padding=metrics().gap_small,
            border_radius=metrics().radius,
            tooltip=item.name,
        )
        if self.browser.category_id != RECENT or self.browser.searching:
            return tile

        async def forget(_: ft.Event[ft.IconButton]) -> None:
            await self.browser.forget(item)
            self._show_items()
            self.update()

        remove = ft.IconButton(
            ft.Icons.CLOSE,
            icon_size=18,
            icon_color=ft.Colors.ON_SURFACE,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            tooltip="Remove from Recently watched",
            on_click=forget,
        )
        return ft.Stack([tile, ft.Container(remove, right=4, top=4)])

    async def _more(self, _: ft.Event[ft.TextButton]) -> None:
        await self.browser.load_more()
        self._show_items()
        self._redraw()

    async def _refresh(self, _: ft.Event[ft.IconButton]) -> None:
        if self._sync_task and not self._sync_task.done():
            return  # already updating
        self._sync_task = asyncio.create_task(self._sync(force=True))

    async def _clear_search(self, _: ft.Event[ft.TextButton]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self.search_box.value = ""
        await self.browser.search("")
        self._show_items()
        self._redraw()

    async def _on_search_change(self, _: ft.Event[ft.TextField]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self._search_task = asyncio.create_task(self._search_later(self.search_box.value or ""))

    async def _search_later(self, text: str) -> None:
        await asyncio.sleep(SEARCH_DELAY)
        await self.browser.search(text)
        self._show_items()
        self._redraw()
