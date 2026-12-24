"""Search everything: one box, results grouped under Live TV, Movies and Series."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.global_search import GlobalSearch, Results
from iptv_app.theme import metrics
from iptv_app.views.parts import CATEGORY_HEIGHT, focus_tile, search_field, section_header
from iptv_core.models import LiveChannel, Movie, Series

SEARCH_DELAY = 0.25  # seconds of quiet typing before searching
HINT = "Search channels, movies and series saved on this device."


class SearchView(ft.Container):
    def __init__(
        self,
        search: GlobalSearch,
        on_play: Callable[[LiveChannel], Awaitable[None]],
        on_open: Callable[[Movie | Series], Awaitable[None]],
    ) -> None:
        self.search = search
        self.on_play = on_play
        self.on_open = on_open
        self._task: asyncio.Task[None] | None = None
        self.box = search_field("Search everything", self._changed, autofocus=True)
        self.message = ft.Text(HINT, color=ft.Colors.ON_SURFACE_VARIANT)
        self.results = ft.ListView(expand=True)
        super().__init__(
            content=ft.Column(
                [
                    section_header("Search", self.box),
                    self.message,
                    self.results,
                ],
                expand=True,
            ),
            padding=metrics().margin,
            expand=True,
        )

    def close(self) -> None:
        if self._task:
            self._task.cancel()

    async def _changed(self, _: ft.Event[ft.TextField]) -> None:
        if self._task:
            self._task.cancel()
        self._task = asyncio.create_task(self._later(self.box.value or ""))

    async def _later(self, text: str) -> None:
        await asyncio.sleep(SEARCH_DELAY)
        await self.show(text)

    async def show(self, text: str) -> None:
        found = await self.search.run(text)
        self.results.controls = self._rows(found)
        if not text.strip():
            self.message.value = HINT
        else:
            parts = ["Nothing matches." if found.empty() else ""]
            if found.not_downloaded:
                names = " and ".join(found.not_downloaded)
                parts.append(f"{names} not downloaded yet: open them once to include them.")
            self.message.value = " ".join(p for p in parts if p)
        with contextlib.suppress(RuntimeError):  # not on screen
            self.update()

    def _rows(self, found: Results) -> list[ft.Control]:
        rows: list[ft.Control] = []
        groups: list[tuple[str, str, list[LiveChannel] | list[Movie] | list[Series]]] = [
            ("Live TV", ft.Icons.LIVE_TV, found.live),
            ("Movies", ft.Icons.MOVIE, found.movies),
            ("Series", ft.Icons.TV, found.series),
        ]
        for title, icon, items in groups:
            if not items:
                continue
            rows.append(ft.Text(title, theme_style=ft.TextThemeStyle.TITLE_MEDIUM))
            rows += [self._row(icon, item) for item in items]
        return rows

    def _row(self, icon: str, item: LiveChannel | Movie | Series) -> ft.Control:
        async def go(_: ft.Event[ft.TextButton]) -> None:
            if isinstance(item, LiveChannel):
                await self.on_play(item)
            else:
                await self.on_open(item)

        return focus_tile(
            ft.Row(
                [
                    ft.Icon(icon, color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Text(
                        item.name, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True
                    ),
                ],
                spacing=metrics().gap,
            ),
            go,
            height=CATEGORY_HEIGHT,
        )
