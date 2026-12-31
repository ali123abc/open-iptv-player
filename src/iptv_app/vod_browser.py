"""State behind the Movies and Series screens, kept free of widgets so it can be tested.

Like Live TV, it browses one category at a time from the local catalogue and searches
through the cache, never loading a whole catalogue (CLAUDE.md rule 3). Unlike Live TV,
categories and titles pass through the language filter (``iptv_core.filters``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from iptv_app.live_browser import FAVOURITES, RECENT
from iptv_core import AuthError, XtreamClient, XtreamError
from iptv_core.cache import Catalogue, Item, SyncProgress
from iptv_core.favourites import Favourites
from iptv_core.filters import CatalogueFilter, is_adult_category
from iptv_core.models import Category, Movie, Series
from iptv_core.progress import Progress, ProgressStore
from iptv_core.recents import Recents
from iptv_core.redact import redact

log = logging.getLogger(__name__)

VodKind = Literal["movie", "series"]
PAGE_SIZE = 120
SEARCH_LIMIT = 200
CONTINUE = "continue"  # pseudo category id, like FAVOURITES and RECENT
HOME = "home"  # pseudo category: the Movies home page (banner and rows), not a list
CONTINUE_LIMIT = 40
NOUN: dict[VodKind, str] = {"movie": "movies", "series": "series"}


@dataclass
class VodBrowser:
    catalogue: Catalogue
    client: XtreamClient
    kind: VodKind
    language: CatalogueFilter = field(default_factory=CatalogueFilter)
    categories: list[Category] = field(default_factory=list)
    hidden_categories: int = 0
    hidden: dict[str, str] = field(default_factory=dict)
    """Categories the user hid (id to name). Shared with the saved settings."""
    adult_categories: list[str] = field(default_factory=list)  # kept off the Home page
    category_id: str | None = None
    items: list[Movie | Series] = field(default_factory=list)
    has_more: bool = False
    favourites: Favourites | None = None
    recents: Recents | None = None
    progress: ProgressStore | None = None
    fractions: dict[int, float] = field(default_factory=dict)  # Continue watching bars
    favourite_ids: set[int] = field(default_factory=set)
    notes: dict[int, str] = field(default_factory=dict)  # Recently watched: episode being watched
    searching: bool = False
    home: bool = False  # list a Home page first (Movies)
    _offset: int = 0

    async def load_categories(self) -> None:
        every = await self.catalogue.categories(self.kind)
        self.categories = self.language.filter_categories(every)
        self.hidden_categories = len(every) - len(self.categories)
        self.adult_categories = [c.category_id for c in every if is_adult_category(c)]
        if self.favourites:
            self.favourite_ids = await self.favourites.ids(self.kind)

    def sidebar(self) -> list[Category]:
        """The categories to list: Favourites and Recent first (when kept), then the provider's."""
        own: list[Category] = []
        if self.home:
            own.append(Category(category_id=HOME, category_name="Home"))
        if self.progress is not None and self.recents is not None:
            own.append(Category(category_id=CONTINUE, category_name="Continue watching"))
        if self.favourites is not None:
            own.append(Category(category_id=FAVOURITES, category_name="Favourites"))
        if self.recents is not None:
            own.append(Category(category_id=RECENT, category_name="Recently watched"))
        return [*own, *(c for c in self.categories if c.category_id not in self.hidden)]

    def hide(self, category_id: str) -> None:
        """Hide a provider category from the list. Search still looks inside it."""
        for c in self.categories:
            if c.category_id == category_id:
                self.hidden[category_id] = c.category_name

    async def record_watched(self, item: Movie | Series, note: str | None = None) -> None:
        """Remember a played title; Recently watched shows it next time it opens."""
        if self.recents is None:
            return
        try:
            await self.recents.record_title(item, note)
        except Exception as exc:  # history must never stop a title from playing
            log.warning("Could not save the recent title: %s", type(exc).__name__)
            return
        if self.category_id == RECENT and not self.searching:
            self.items = await self.recents.titles(self.kind)
            self.notes = await self.recents.notes(self.kind)

    async def forget(self, item: Movie | Series) -> None:
        """Take a title off Recently watched (its resume point stays)."""
        if self.recents is None:
            return
        await self.recents.forget_title(item)
        ident = _id(item)
        self.items = [i for i in self.items if _id(i) != ident or type(i) is not type(item)]

    def is_favourite(self, item: Movie | Series) -> bool:
        return _id(item) in self.favourite_ids

    async def toggle_favourite(self, item: Movie | Series) -> bool:
        """Star or unstar ``item``; returns whether it is a favourite now."""
        if self.favourites is None:
            return False
        starred = await self.favourites.toggle(item)
        if starred:
            self.favourite_ids.add(_id(item))
        else:
            self.favourite_ids.discard(_id(item))
        return starred

    async def refresh_if_stale(
        self, force: bool = False, on_progress: Callable[[SyncProgress], None] | None = None
    ) -> str | None:
        """Sync this kind when the cache is old. Returns an error message, if any.

        On failure the cached list stays usable.
        """
        if not force and not await self.catalogue.is_stale(self.kind):
            return None
        noun = NOUN[self.kind]
        try:
            await self.catalogue.sync(self.client, kinds=[self.kind], on_progress=on_progress)
        except AuthError:
            return (
                "The server no longer accepts this account (it may have expired). "
                "Showing the saved list; sign out and in again to check."
            )
        except XtreamError as exc:
            # No traceback: the chained httpx error can hold the URL with credentials.
            log.warning("%s sync failed: %s", noun.capitalize(), redact(str(exc)))
            return f"Couldn't update the {noun} list. Showing the saved list."
        await self.load_categories()
        return None

    async def open_category(self, category_id: str) -> None:
        self.category_id = category_id
        self.searching = False
        self.items = []
        self._offset = 0
        await self.load_more()

    async def load_more(self) -> None:
        if self.category_id is None:
            return
        if self.category_id == HOME:
            self.has_more = False  # the view draws rows from ``movies_home``
            return
        if self.category_id == FAVOURITES:
            # The user's own picks: shown whatever the language filter says.
            if self.favourites and not self.items:
                saved = await self.favourites.items(self.kind)
                self.items = [i for i in saved if isinstance(i, Movie | Series)]
            self.has_more = False
            return
        if self.category_id == CONTINUE:
            if self.progress and self.recents and not self.items:
                await self._load_continue(self.progress, self.recents)
            self.has_more = False
            return
        if self.category_id == RECENT:
            if self.recents and not self.items:
                self.items = await self.recents.titles(self.kind)
                self.notes = await self.recents.notes(self.kind)
            self.has_more = False
            return
        page = await self.catalogue.items_in_category(
            self.kind, self.category_id, limit=PAGE_SIZE + 1, offset=self._offset
        )
        self.has_more = len(page) > PAGE_SIZE
        page = page[:PAGE_SIZE]
        self._offset += len(page)
        self.items += self._keep(page)

    async def _load_continue(self, progress: ProgressStore, recents: Recents) -> None:
        """Started, unfinished titles. Only stored entries are read; no catalogue is loaded."""
        found = await self.continue_found(progress, recents)
        self.items = [item for item, _ in found]
        self.fractions = {_id(item): p.fraction for item, p in found}
        self.notes = await recents.notes(self.kind)

    async def continue_found(
        self, progress: ProgressStore, recents: Recents
    ) -> list[tuple[Movie | Series, Progress]]:
        entries = await progress.recent(limit=400)
        links = await progress.series_of([e.key for e in entries if e.key.startswith("episode:")])
        titles = await recents.titles(self.kind)
        return continue_watching(self.kind, entries, links, titles)[:CONTINUE_LIMIT]

    def visible(self, items: Sequence[Item]) -> list[Movie | Series]:
        """Titles the language filter and hidden categories allow (as search does)."""
        allowed = {c.category_id for c in self.categories}
        return [
            i
            for i in self._keep(items)
            if not self.language.enabled or i.category_id in allowed or i.category_id is None
        ]

    async def search(self, text: str) -> None:
        """Replace the list with matches; empty text goes back to the category."""
        if not text.strip():
            if self.category_id is not None:
                await self.open_category(self.category_id)
            return
        if self.language.enabled and not self.categories:
            await self.load_categories()
        # Over-fetch while filtering, so hidden matches don't leave the list short.
        limit = SEARCH_LIMIT * (3 if self.language.enabled else 1)
        hits = await self.catalogue.search(text, kinds=[self.kind], limit=limit)
        self.searching = True
        self.items = self.visible(hits)[:SEARCH_LIMIT]
        self.has_more = False

    def _keep(self, items: Sequence[Item]) -> list[Movie | Series]:
        return [
            i
            for i in items
            if isinstance(i, Movie | Series) and self.language.title_allowed(i.name)
        ]


def continue_watching(
    kind: VodKind,
    entries: Sequence[Progress],
    links: dict[str, int],
    titles: Sequence[Movie | Series],
) -> list[tuple[Movie | Series, Progress]]:
    """Pair stored progress with the titles seen recently; most recent first.

    Movies match by id. An episode counts for its series (once, by its latest entry), and
    only when its series link is known. Entries whose title is no longer in Recently
    watched are left out: there is nothing to open for them.
    """
    by_id = {_id(t): t for t in titles if isinstance(t, Movie if kind == "movie" else Series)}
    found: list[tuple[Movie | Series, Progress]] = []
    seen: set[int] = set()
    for entry in sorted(entries, key=lambda e: e.updated_at, reverse=True):
        prefix, _, raw = entry.key.partition(":")
        if kind == "movie" and prefix == "movie" and raw.isdigit():
            title_id = int(raw)
        elif kind == "series" and prefix == "episode" and entry.key in links:
            title_id = links[entry.key]
        else:
            continue
        title = by_id.get(title_id)
        if title is not None and title_id not in seen:
            seen.add(title_id)
            found.append((title, entry))
    return found


def _id(item: Movie | Series) -> int:
    return item.stream_id if isinstance(item, Movie) else item.series_id
