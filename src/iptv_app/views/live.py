"""Live TV: categories on the left, channels on the right, search on top."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.guide_service import Guide, NowNext, clock_time
from iptv_app.live_browser import FAVOURITES, FOOTBALL, RECENT, LiveBrowser
from iptv_app.theme import metrics
from iptv_app.views.parts import (
    CATEGORY_HEIGHT,
    CATEGORY_WIDTH,
    category_tile,
    do_nothing,
    search_field,
    section_header,
    skeleton_rows,
    sync_progress_fraction,
    sync_progress_text,
    try_again_button,
)
from iptv_core.cache import SyncProgress
from iptv_core.models import LiveChannel

clock = time.time  # replaced in tests
ROW_HEIGHT = 84  # with the gap below
PROGRESS_WIDTH = 120
SEARCH_DELAY = 0.25  # seconds of quiet typing before searching
NO_MATCH = "No channels match."
NO_FAVOURITES = "No favourites yet. Click the star next to a channel to add it here."
NO_RECENT = "Channels you watch will show here."


def _logo(channel: LiveChannel) -> ft.Control:
    """Every logo sits in the same box, so names line up whatever the provider sends."""
    placeholder = ft.Icon(ft.Icons.LIVE_TV, size=24, color=ft.Colors.ON_SURFACE_VARIANT)
    return ft.Container(
        ft.Image(src=channel.stream_icon, fit=ft.BoxFit.CONTAIN, error_content=placeholder)
        if channel.stream_icon
        else placeholder,
        width=64,
        height=48,
        alignment=ft.Alignment.CENTER,
        bgcolor=ft.Colors.SURFACE_DIM,
        border_radius=metrics().radius_small,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )


OWN_ICONS = {
    FAVOURITES: ft.Icons.STAR,
    RECENT: ft.Icons.HISTORY,
    FOOTBALL: ft.Icons.SPORTS_SOCCER,
}


class LiveView(ft.Container):
    def __init__(
        self,
        browser: LiveBrowser,
        on_play: Callable[[LiveChannel], Awaitable[None]],
        on_category_opened: Callable[[str], Awaitable[None]],
        on_sign_out: Callable[[], Awaitable[None]],
        start_category: str | None = None,
        on_guide_source: Callable[[str], Awaitable[None]] | None = None,
        on_categories_hidden: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.browser = browser
        self.on_categories_hidden = on_categories_hidden or do_nothing
        self.guide: Guide | None = None
        self.on_guide_source = on_guide_source
        self._now: dict[str, NowNext] = {}
        self._looked_up: set[str] = set()
        self._guide_task: asyncio.Task[None] | None = None
        self.on_play = on_play
        self.on_category_opened = on_category_opened
        self.start_category = start_category
        self._search_task: asyncio.Task[None] | None = None
        self._football_task: asyncio.Task[None] | None = None
        self._started = False

        self.categories = ft.ListView(item_extent=CATEGORY_HEIGHT, expand=True)
        self.channels = ft.ListView(item_extent=ROW_HEIGHT, expand=True)
        self.message = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.progress = ft.ProgressBar(visible=False)
        self.retry = try_again_button(self._refresh)
        self.clear = ft.TextButton("Clear search", visible=False, on_click=self._clear_search)
        self.search_box = search_field("Search channels", self._on_search_change)

        async def sign_out(_: ft.Event[ft.IconButton]) -> None:
            await on_sign_out()

        header = section_header(
            "Live TV",
            self.search_box,
            [
                ft.IconButton(ft.Icons.REFRESH, tooltip="Update channels", on_click=self._refresh),
                ft.IconButton(
                    ft.Icons.EVENT_NOTE, tooltip="TV guide source", on_click=self._guide_clicked
                ),
                ft.IconButton(ft.Icons.LOGOUT, tooltip="Sign out", on_click=sign_out),
            ],
        )
        body = ft.Row(
            [
                ft.Container(self.categories, width=CATEGORY_WIDTH),
                ft.Column([self.message, self.retry, self.clear, self.channels], expand=True),
            ],
            expand=True,
        )
        super().__init__(
            content=ft.Column([header, self.progress, body], expand=True),
            padding=metrics().margin,
            expand=True,
        )

    # ---- Lifecycle ------------------------------------------------------------------

    def close(self) -> None:
        """Stop background work when this view is replaced, e.g. by a theme change."""
        for task in (self._guide_task, self._search_task, self._football_task):
            if task:
                task.cancel()

    async def start(self) -> None:
        """Load and show the list. Only once, and only after the view is on the page."""
        if self._started:
            return
        self._started = True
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
        self.retry.visible = False
        if not self.browser.categories:
            self.channels.controls = skeleton_rows()
        self.update()
        first_load = not self.browser.categories
        self.progress.value = None

        def on_progress(p: SyncProgress) -> None:
            if not first_load:
                return
            self.progress.value = sync_progress_fraction(p)
            self.message.value = sync_progress_text("channels", p)
            self.update()

        error = await self.browser.refresh_if_stale(force=force, on_progress=on_progress)
        self.progress.visible = False
        self.message.value = error or ""
        self.retry.visible = bool(error)
        if error and not self.browser.categories:
            self.channels.controls = []
        await self._show_categories()

    async def _show_categories(self) -> None:
        cats = self.browser.categories
        if self.browser.category_id is None and cats:
            shown = self.browser.sidebar()
            ids = {c.category_id for c in shown}
            real = [c for c in shown if c.category_id in {k.category_id for k in cats}]
            if real:
                first = self.start_category if self.start_category in ids else real[0].category_id
                await self._open(first)
            else:
                self.channels.controls = []  # everything is hidden: don't leave a stale list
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
        if not cats and not self.message.value:
            self.message.value = "This account has no live channels."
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
            self.search_box.value = ""
            await self._open(category_id)
            for tile, cat in zip(self.categories.controls, self.browser.sidebar(), strict=True):
                if isinstance(tile, ft.ListTile):
                    tile.selected = cat.category_id == category_id
            self.update()
            await self.on_category_opened(category_id)

        return handler

    async def _open(self, category_id: str) -> None:
        await self.stop_football()
        await self.browser.open_category(category_id)
        if category_id == FOOTBALL:
            self._football_task = asyncio.create_task(self._scan_football())
        self._show_channels()

    async def stop_football(self) -> None:
        """Cancel a running check and wait for its stream to close (one stream per line)."""
        task = self._football_task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.browser.category_id == FOOTBALL:
                self.browser.football_note = "Check stopped. Open Football now again to retry."
                self._show_channels()
                with contextlib.suppress(RuntimeError):  # not on screen
                    self.update()

    async def _scan_football(self) -> None:
        def changed() -> None:
            self._show_channels()
            with contextlib.suppress(RuntimeError):  # not on screen
                self.update()

        await self.browser.scan_football(changed)

    def _show_channels(self) -> None:
        rows: list[ft.Control] = [self._channel_row(c) for c in self.browser.channels]
        if self.browser.has_more:
            rows.append(ft.TextButton("Show more", on_click=self._more))
        self.channels.controls = rows
        self.clear.visible = bool(self.search_box.value) and not self.browser.channels
        self._want_guide()
        hints = (NO_MATCH, NO_FAVOURITES, NO_RECENT)  # football's note is set every time
        if self.search_box.value and not self.browser.channels:
            self.message.value = NO_MATCH
        elif self.browser.category_id == FOOTBALL:
            self.message.value = self.browser.football_note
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

        star = None
        if self.browser.favourites is not None:
            starred = channel.stream_id in self.browser.favourite_ids
            star = ft.IconButton(
                ft.Icons.STAR if starred else ft.Icons.STAR_BORDER,
                icon_color=ft.Colors.PRIMARY if starred else ft.Colors.ON_SURFACE_VARIANT,
                tooltip="Remove from favourites" if starred else "Add to favourites",
                on_click=self._star_clicked(channel),
            )
        remove = None
        if self.browser.category_id == RECENT and not self.browser.searching:
            remove = ft.IconButton(
                ft.Icons.CLOSE,
                icon_color=ft.Colors.ON_SURFACE_VARIANT,
                tooltip="Remove from Recent",
                on_click=self._forget_clicked(channel),
            )
        info = self._now.get(channel.name)
        # The guide is only looked up now and then: leave out a programme that has ended.
        now = info.now if info and info.now and info.now.stop > clock() else None
        trailing = [self._progress(info)] if info and now else []
        return ft.ListTile(
            leading=_logo(channel),
            title=ft.Text(
                channel.name,
                theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            subtitle=ft.Text(
                now.title,
                color=ft.Colors.ON_SURFACE_VARIANT,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
            if now
            else None,
            trailing=ft.Row(
                [*trailing, *([star] if star else []), *([remove] if remove else [])], tight=True
            ),
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            # A tile keeps its content at the top of a taller row, so pad it to the middle.
            min_vertical_padding=16 if now else 27,
            margin=ft.Margin.only(bottom=metrics().gap_small),
            on_click=play,
        )

    def _progress(self, info: NowNext) -> ft.Control:
        assert info.now is not None
        until = clock_time(info.now.stop)
        return ft.Column(
            [
                ft.Text(
                    f"Until {until}" if until else "",
                    theme_style=ft.TextThemeStyle.BODY_SMALL,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                ),
                ft.ProgressBar(
                    value=info.progress(clock()),
                    width=PROGRESS_WIDTH,
                    bgcolor=ft.Colors.OUTLINE_VARIANT,
                    border_radius=metrics().gap_tiny,
                ),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=metrics().gap_tiny,
        )

    # ---- Guide ----------------------------------------------------------------------

    async def guide_updated(self, guide: Guide | None) -> None:
        """New guide data (or none): look up the rows again."""
        self.guide = guide
        self._now, self._looked_up = {}, set()
        await self._lookup_guide()

    def _want_guide(self) -> None:
        """Look up rows not yet seen, in the background: the guide never delays the list."""
        names = {c.name for c in self.browser.channels} - self._looked_up
        if self.guide is None or not self.guide.enabled or not names:
            return
        if self._guide_task is None or self._guide_task.done():
            self._guide_task = asyncio.create_task(self._lookup_guide())

    async def _lookup_guide(self) -> None:
        if self.guide is None:
            self._show_channels()
            return
        while True:  # rows can change while a lookup runs: catch up before drawing
            names = [c.name for c in self.browser.channels if c.name not in self._looked_up]
            if not names:
                break
            ids = {c.name: c.epg_channel_id for c in self.browser.channels if c.epg_channel_id}
            self._now.update(await self.guide.lookup(names, ids))
            self._looked_up.update(names)
        self._show_channels()
        with contextlib.suppress(RuntimeError):  # not on screen
            self.update()

    def guide_dialog(self) -> ft.AlertDialog:
        field = ft.TextField(
            label="Guide (XMLTV) address",
            hint_text="Leave empty to use your account's own guide",
            password=True,
            can_reveal_password=True,
            autofocus=True,
            value=self.guide.custom_url if self.guide and self.guide.custom_url else "",
            width=480,
        )

        async def save(_: ft.Event[ft.TextButton]) -> None:
            dialog.open = False
            with contextlib.suppress(RuntimeError):
                dialog.update()
            if self.on_guide_source is not None:
                await self.on_guide_source(field.value or "")

        async def cancel(_: ft.Event[ft.TextButton]) -> None:
            dialog.open = False
            with contextlib.suppress(RuntimeError):
                dialog.update()

        dialog = ft.AlertDialog(
            title=ft.Text("TV guide source"),
            content=ft.Column(
                [
                    ft.Text(
                        "By default the app asks your account for its own guide. To use "
                        "another, paste an XMLTV address. It is kept in the system keychain.",
                        theme_style=ft.TextThemeStyle.BODY_SMALL,
                    ),
                    field,
                ],
                tight=True,
            ),
            actions=[
                ft.TextButton("Cancel", on_click=cancel),
                ft.TextButton("Save", on_click=save),
            ],
        )
        return dialog

    async def _guide_clicked(self, _: ft.Event[ft.IconButton]) -> None:
        self.page.show_dialog(self.guide_dialog())

    def _star_clicked(
        self, channel: LiveChannel
    ) -> Callable[[ft.Event[ft.IconButton]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.IconButton]) -> None:
            await self.browser.toggle_favourite(channel)
            self._show_channels()
            self.update()

        return handler

    def _forget_clicked(
        self, channel: LiveChannel
    ) -> Callable[[ft.Event[ft.IconButton]], Awaitable[None]]:
        async def handler(_: ft.Event[ft.IconButton]) -> None:
            await self.browser.forget(channel)
            self._show_channels()
            self.update()

        return handler

    async def _more(self, _: ft.Event[ft.TextButton]) -> None:
        await self.browser.load_more()
        self._show_channels()
        self.update()

    async def _refresh(self, _: ft.Event[ft.IconButton]) -> None:
        if self.progress.visible:
            return  # already updating
        await self._sync(force=True)

    async def _clear_search(self, _: ft.Event[ft.TextButton]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self.search_box.value = ""
        await self.browser.search("")
        self._show_channels()
        self.update()

    async def _on_search_change(self, _: ft.Event[ft.TextField]) -> None:
        if self._search_task:
            self._search_task.cancel()
        self._search_task = asyncio.create_task(self._search_later(self.search_box.value or ""))

    async def _search_later(self, text: str) -> None:
        await asyncio.sleep(SEARCH_DELAY)
        await self.browser.search(text)
        self._show_channels()
        self.update()
