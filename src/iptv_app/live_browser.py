"""State behind the live TV screen, kept free of widgets so it can be tested."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from iptv_app.football_service import CHECKING, FootballResult, checking_note
from iptv_core import AuthError, XtreamClient, XtreamError
from iptv_core.cache import Catalogue, SyncProgress
from iptv_core.favourites import Favourites
from iptv_core.models import Category, LiveChannel
from iptv_core.recents import Recents
from iptv_core.redact import redact

log = logging.getLogger(__name__)

PAGE_SIZE = 300
SEARCH_LIMIT = 200
FAVOURITES = "favourites"  # pseudo category ids; provider ids are numeric
RECENT = "recent"
FOOTBALL = "football"
FootballRunner = Callable[
    [Callable[[LiveChannel], None], Callable[[int], None]], Awaitable["FootballResult"]
]


@dataclass
class LiveBrowser:
    catalogue: Catalogue
    client: XtreamClient
    categories: list[Category] = field(default_factory=list)
    category_id: str | None = None
    channels: list[LiveChannel] = field(default_factory=list)
    has_more: bool = False
    favourites: Favourites | None = None
    favourite_ids: set[int] = field(default_factory=set)
    searching: bool = False
    recents: Recents | None = None
    hidden: dict[str, str] = field(default_factory=dict)
    """Categories the user hid (id to name). Shared with the saved settings."""
    football: FootballRunner | None = None
    football_note: str = ""

    async def load_categories(self) -> None:
        self.categories = await self.catalogue.categories("live")
        if self.favourites:
            self.favourite_ids = await self.favourites.ids("live")

    def sidebar(self) -> list[Category]:
        """The categories to list: Favourites and Recent first (when kept), then the provider's."""
        own = []
        if self.football is not None:
            own.append(Category(category_id=FOOTBALL, category_name="Football now"))
        if self.favourites is not None:
            own.append(Category(category_id=FAVOURITES, category_name="Favourites"))
        if self.recents is not None:
            own.append(Category(category_id=RECENT, category_name="Recent"))
        return [*own, *(c for c in self.categories if c.category_id not in self.hidden)]

    def hide(self, category_id: str) -> None:
        """Hide a provider category from the list. Favourites and Recent can't be hidden."""
        for c in self.categories:
            if c.category_id == category_id:
                self.hidden[category_id] = c.category_name

    async def record_play(self, channel: LiveChannel) -> None:
        """Remember a played channel; the Recent list shows it next time it opens."""
        if self.recents is None:
            return
        try:
            await self.recents.record(channel)
            if self.category_id == RECENT and not self.searching:
                self.channels = await self.recents.channels()
        except sqlite3.Error as exc:  # never stands in the way of playback
            log.warning("Could not save the recent channel: %s", type(exc).__name__)

    async def toggle_favourite(self, channel: LiveChannel) -> bool:
        """Star or unstar ``channel``; returns whether it is a favourite now."""
        if self.favourites is None:
            return False
        starred = await self.favourites.toggle(channel)
        if starred:
            self.favourite_ids.add(channel.stream_id)
        else:
            self.favourite_ids.discard(channel.stream_id)
            if self.category_id == FAVOURITES and not self.searching:
                self.channels = [c for c in self.channels if c.stream_id != channel.stream_id]
        return starred

    async def refresh_if_stale(
        self, force: bool = False, on_progress: Callable[[SyncProgress], None] | None = None
    ) -> str | None:
        """Sync live channels when the cache is old. Returns an error message, if any.

        On failure the cached channels stay usable.
        """
        if not force and not await self.catalogue.is_stale("live"):
            return None
        try:
            await self.catalogue.sync(self.client, kinds=["live"], on_progress=on_progress)
        except AuthError:
            return (
                "The server no longer accepts this account (it may have expired). "
                "Showing the saved list; sign out and in again to check."
            )
        except XtreamError as exc:
            # No traceback: the chained httpx error can hold the URL with credentials.
            log.warning("Live channel sync failed: %s", redact(str(exc)))
            return "Couldn't update the channel list. Showing the saved list."
        await self.load_categories()
        return None

    async def open_category(self, category_id: str) -> None:
        self.category_id = category_id
        self.searching = False
        self.channels = []
        await self.load_more()

    async def forget(self, channel: LiveChannel) -> None:
        """Take a channel off the Recent list."""
        if self.recents is None:
            return
        await self.recents.forget_channel(channel)
        self.channels = [c for c in self.channels if c.stream_id != channel.stream_id]

    async def load_more(self) -> None:
        if self.category_id is None:
            return
        if self.category_id == FAVOURITES:
            if self.favourites and not self.channels:
                items = await self.favourites.items("live")
                self.channels = [c for c in items if isinstance(c, LiveChannel)]
            self.has_more = False
            return
        if self.category_id == FOOTBALL:
            self.has_more = False  # filled by scan_football, as each channel is confirmed
            return
        if self.category_id == RECENT:
            if self.recents and not self.channels:
                self.channels = await self.recents.channels()
            self.has_more = False
            return
        page = await self.catalogue.items_in_category(
            "live", self.category_id, limit=PAGE_SIZE + 1, offset=len(self.channels)
        )
        self.has_more = len(page) > PAGE_SIZE
        self.channels += [c for c in page[:PAGE_SIZE] if isinstance(c, LiveChannel)]

    async def scan_football(self, on_change: Callable[[], None]) -> None:
        """Fill the list with channels showing football now, each shown as it is confirmed."""
        if self.football is None:
            return
        self.channels = []
        self.football_note = CHECKING

        def found(channel: LiveChannel) -> None:
            if self.category_id == FOOTBALL and not self.searching:
                self.channels.append(channel)
                on_change()

        def left(count: int) -> None:
            self.football_note = checking_note(count)
            on_change()

        result = await self.football(found, left)
        self.football_note = result.note()
        on_change()

    async def search(self, text: str) -> None:
        """Replace the channel list with matches; empty text goes back to the category."""
        if not text.strip():
            if self.category_id is not None:
                await self.open_category(self.category_id)
            return
        hits = await self.catalogue.search(text, kinds=["live"], limit=SEARCH_LIMIT)
        self.searching = True
        self.channels = [c for c in hits if isinstance(c, LiveChannel)]
        self.has_more = False
