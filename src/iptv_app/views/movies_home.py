"""The Movies home page: a rotating film banner, then rows of posters."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.movies_home import Banner, HomeRow
from iptv_app.theme import metrics
from iptv_app.views.parts import poster
from iptv_core.models import Movie

BANNER_HEIGHT = 300
BANNER_SECONDS = 7
TILE_WIDTH = 140

OnMovie = Callable[[Movie], Awaitable[None]]
OnCategory = Callable[[str], Awaitable[None]]


class HomePane(ft.Column):
    """Banner on top, rows below. ``set_rows`` and ``set_banners`` fill it in as data arrives."""

    def __init__(self, on_open: OnMovie, on_play: OnMovie, on_see_all: OnCategory) -> None:
        self.on_open = on_open
        self.on_play = on_play
        self.on_see_all = on_see_all
        self._banners: list[Banner] = []
        self._index = 0
        self._rotate: asyncio.Task[None] | None = None
        self.banner_box = ft.Container(visible=False)
        self.rows_box = ft.Column(spacing=metrics().gap_large)
        super().__init__(
            [self.banner_box, self.rows_box],
            spacing=metrics().gap_large,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    def close(self) -> None:
        if self._rotate:
            self._rotate.cancel()

    # ---- Rows -----------------------------------------------------------------------

    def set_rows(self, rows: list[HomeRow]) -> None:
        self.rows_box.controls = [self._row(r) for r in rows]

    def _row(self, row: HomeRow) -> ft.Control:
        async def see_all(_: ft.Event[ft.TextButton]) -> None:
            if row.category_id:
                await self.on_see_all(row.category_id)

        head: list[ft.Control] = [
            ft.Text(row.title, theme_style=ft.TextThemeStyle.TITLE_LARGE, expand=True)
        ]
        if row.category_id:
            head.append(ft.TextButton("See all", icon=ft.Icons.ARROW_FORWARD, on_click=see_all))
        tiles = [self._tile(m, row.fractions.get(m.stream_id)) for m in row.movies]
        return ft.Column(
            [
                ft.Row(head),
                ft.Row(tiles, scroll=ft.ScrollMode.AUTO, spacing=metrics().gap_small),
            ],
            spacing=metrics().gap_small,
        )

    def _tile(self, movie: Movie, fraction: float | None) -> ft.Control:
        async def open_it(_: ft.Event[ft.Container]) -> None:
            await self.on_open(movie)

        lines: list[ft.Control] = [poster(movie)]
        if fraction is not None:
            lines.append(
                ft.ProgressBar(
                    value=fraction,
                    color=ft.Colors.PRIMARY,
                    bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                )
            )
        lines.append(
            ft.Text(
                movie.name,
                theme_style=ft.TextThemeStyle.TITLE_SMALL,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        return ft.Container(
            ft.Column(lines, spacing=metrics().gap_small),
            width=TILE_WIDTH,
            on_click=open_it,
            ink=True,
            padding=metrics().gap_small,
            border_radius=metrics().radius,
            tooltip=movie.name,
        )

    # ---- Banner ---------------------------------------------------------------------

    def set_banners(self, banners: list[Banner]) -> None:
        """Show the banner; with none (no wide artwork) it stays hidden."""
        if self._rotate:
            self._rotate.cancel()
        self._banners = banners
        self._index = 0
        self.banner_box.visible = bool(banners)
        if not banners:
            return
        self._draw_banner()
        if len(banners) > 1:
            with contextlib.suppress(RuntimeError):  # no event loop in an off-screen test
                self._rotate = asyncio.create_task(self._rotating())

    async def _rotating(self) -> None:
        while True:
            await asyncio.sleep(BANNER_SECONDS)
            if not self.visible:
                continue  # Home is not showing: no need to change the picture
            self.show_banner((self._index + 1) % len(self._banners))
            with contextlib.suppress(RuntimeError):  # not on screen
                self.banner_box.update()

    def show_banner(self, index: int) -> None:
        self._index = index
        self._draw_banner()

    def _draw_banner(self) -> None:
        b = self._banners[self._index]

        async def play(_: ft.Event[ft.Button]) -> None:
            await self.on_play(b.movie)

        async def more(_: ft.Event[ft.Button]) -> None:
            await self.on_open(b.movie)

        def dot(i: int) -> ft.Control:
            def go(_: ft.Event[ft.Container]) -> None:
                self.show_banner(i)
                self.banner_box.update()

            return ft.Container(
                width=26 if i == self._index else 9,
                height=9,
                border_radius=9,
                bgcolor=ft.Colors.PRIMARY if i == self._index else ft.Colors.OUTLINE,
                on_click=go,
                animate=200,
            )

        text = ft.Column(
            [
                ft.Text(b.movie.name, theme_style=ft.TextThemeStyle.HEADLINE_LARGE, max_lines=2),
                ft.Text(b.meta, color=ft.Colors.ON_SURFACE_VARIANT),
                ft.Text(b.plot, max_lines=3, overflow=ft.TextOverflow.ELLIPSIS),
                ft.Row(
                    [
                        ft.Button("Play", icon=ft.Icons.PLAY_ARROW, on_click=play),
                        ft.OutlinedButton("More info", icon=ft.Icons.INFO_OUTLINE, on_click=more),
                    ]
                ),
                ft.Row([dot(i) for i in range(len(self._banners))], spacing=metrics().gap_small),
            ],
            spacing=metrics().gap_small,
            alignment=ft.MainAxisAlignment.END,
            width=460,
        )
        shade = ft.Container(
            left=0,
            right=0,
            top=0,
            bottom=0,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.CENTER_LEFT,
                end=ft.Alignment.CENTER_RIGHT,
                colors=[
                    ft.Colors.with_opacity(0.95, ft.Colors.SURFACE),
                    ft.Colors.with_opacity(0.7, ft.Colors.SURFACE),
                    ft.Colors.with_opacity(0.0, ft.Colors.SURFACE),
                ],
                stops=[0.0, 0.45, 0.85],
            ),
        )
        self.banner_box.content = ft.Stack(
            [
                ft.Image(src=b.backdrop, fit=ft.BoxFit.COVER, left=0, right=0, top=0, bottom=0),
                shade,
                ft.Container(
                    text,
                    padding=metrics().gap_large,
                    alignment=ft.Alignment.BOTTOM_LEFT,
                    left=0,
                    right=0,
                    top=0,
                    bottom=0,
                ),
            ],
            height=BANNER_HEIGHT,
        )
        self.banner_box.height = BANNER_HEIGHT
        self.banner_box.border_radius = metrics().radius * 1.5
        self.banner_box.clip_behavior = ft.ClipBehavior.ANTI_ALIAS
        self.banner_box.bgcolor = ft.Colors.SURFACE_CONTAINER
