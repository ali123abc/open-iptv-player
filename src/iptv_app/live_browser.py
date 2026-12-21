"""State behind the live TV screen, kept free of widgets so it can be tested."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from iptv_core import AuthError, XtreamClient, XtreamError
from iptv_core.cache import Catalogue
from iptv_core.models import Category, LiveChannel
from iptv_core.redact import redact

log = logging.getLogger(__name__)

PAGE_SIZE = 300
SEARCH_LIMIT = 200


@dataclass
class LiveBrowser:
    catalogue: Catalogue
    client: XtreamClient
    categories: list[Category] = field(default_factory=list)
    category_id: str | None = None
    channels: list[LiveChannel] = field(default_factory=list)
    has_more: bool = False

    async def load_categories(self) -> None:
        self.categories = await self.catalogue.categories("live")

    async def refresh_if_stale(self, force: bool = False) -> str | None:
        """Sync live channels when the cache is old. Returns an error message, if any.

        On failure the cached channels stay usable.
        """
        if not force and not await self.catalogue.is_stale("live"):
            return None
        try:
            await self.catalogue.sync(self.client, kinds=["live"])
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
        self.channels = []
        await self.load_more()

    async def load_more(self) -> None:
        if self.category_id is None:
            return
        page = await self.catalogue.items_in_category(
            "live", self.category_id, limit=PAGE_SIZE + 1, offset=len(self.channels)
        )
        self.has_more = len(page) > PAGE_SIZE
        self.channels += [c for c in page[:PAGE_SIZE] if isinstance(c, LiveChannel)]

    async def search(self, text: str) -> None:
        """Replace the channel list with matches; empty text goes back to the category."""
        if not text.strip():
            if self.category_id is not None:
                await self.open_category(self.category_id)
            return
        hits = await self.catalogue.search(text, kinds=["live"], limit=SEARCH_LIMIT)
        self.channels = [c for c in hits if isinstance(c, LiveChannel)]
        self.has_more = False
