"""The Guide tab: channels down the side, two hours across, programmes as blocks.

Built to be read from a sofa: large text, a clear highlight and arrow-key movement
(the Firestick remote sends arrows, OK and Back). Rule 6: the grid is drawn from the
channel list first and filled in as guide data arrives; playback never waits for it.
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.guide_grid import HOUR, WINDOW, Cell, GuideGrid
from iptv_app.guide_service import Guide, clock_time
from iptv_app.theme import metrics
from iptv_core.models import LiveChannel

CHANNEL_WIDTH = 220
ROW_HEIGHT = 72
NO_CHANNELS = "Open a category in Live TV first, then come back to see its guide."
NO_GUIDE = "No guide source yet. Use the guide button above to add a guide address."
NO_DATA = (
    "The guide has nothing for these channels in this time. If every category looks like "
    "this, your account has no guide. If your provider gave you a separate guide address, "
    "add it here."
)
ENTER_KEYS = {"ENTER", "NUMPAD ENTER", "SELECT", " "}


class GuideView(ft.Container):
    def __init__(
        self,
        grid: GuideGrid,
        channels: Callable[[], list[LiveChannel]],
        on_play: Callable[[LiveChannel], Awaitable[None]],
        on_guide_source: Callable[[], None],
    ) -> None:
        self.grid = grid
        self._channels = channels
        self.on_play = on_play
        self._loads = 0  # a late answer for an old window or category is dropped
        self._opened_for: list[int] | None = None

        self.status = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.message = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)

        def add_address(_: ft.Event[ft.Button]) -> None:
            on_guide_source()

        # Shown with the "no guide" messages, so the way out is right where the problem is.
        self.add_source = ft.Button(
            "Add a guide address", icon=ft.Icons.EVENT_NOTE, on_click=add_address, visible=False
        )
        self.time_scale = ft.Row(spacing=0)
        self.rows = ft.ListView(item_extent=ROW_HEIGHT, expand=True)
        self.marker = ft.Container(ignore_interactions=True, expand=True)

        async def earlier(_: ft.Event[ft.IconButton]) -> None:
            await self._moved(self.grid.shift(-1))

        async def later(_: ft.Event[ft.IconButton]) -> None:
            await self._moved(self.grid.shift(1))

        async def now(_: ft.Event[ft.Button]) -> None:
            await self._moved(self.grid.jump_to_now())

        header = ft.Row(
            [
                ft.Text("Guide", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                ft.Container(expand=True),
                ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="Earlier", on_click=earlier),
                ft.Button("Now", on_click=now),
                ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="Later", on_click=later),
                ft.IconButton(
                    ft.Icons.EVENT_NOTE,
                    tooltip="TV guide source",
                    on_click=lambda _: on_guide_source(),
                ),
            ],
            spacing=metrics().gap,
        )
        body = ft.Stack(
            [
                self.rows,
                ft.Container(
                    self.marker,
                    left=CHANNEL_WIDTH + metrics().gap_tiny,
                    right=0,
                    top=0,
                    bottom=0,
                    ignore_interactions=True,
                ),
            ],
            expand=True,
        )
        super().__init__(
            content=ft.Column(
                [header, self.status, self.message, self.add_source, self.time_scale, body],
                expand=True,
                spacing=metrics().gap_small,
            ),
            padding=metrics().margin,
            expand=True,
        )

    # ---- Lifecycle ------------------------------------------------------------------

    async def open(self) -> None:
        """The tab was chosen. Start afresh only when the Live TV category has changed, so
        coming back from the player finds the same channel and time."""
        channels = self._channels()
        ids = [c.stream_id for c in channels]
        if ids != self._opened_for:
            self._opened_for = ids
            self.grid.reset(channels)
        self._draw()
        await self._load()

    async def guide_updated(self, guide: Guide | None) -> None:
        """New guide data, or none: look the window up again."""
        self.grid.guide = guide
        self._draw()
        if self._opened_for is not None:
            await self._load()

    async def _load(self) -> None:
        self._loads += 1
        mine = self._loads
        await self.grid.load()
        if mine != self._loads:
            return
        self._draw()

    async def _moved(self, window_changed: bool) -> None:
        self._draw()
        if window_changed:
            await self._load()

    # ---- Keys -----------------------------------------------------------------------

    async def handle_key(self, key: str) -> bool:
        """Arrows move, OK plays. Returns whether the key was used."""
        key = key.upper()
        if key == "ARROW UP" or key == "ARROW DOWN":
            self.grid.move_row(-1 if key == "ARROW UP" else 1)
            self._draw()
            await self._scroll_to_selection()
        elif key == "ARROW LEFT" or key == "ARROW RIGHT":
            await self._moved(self.grid.move_across(-1 if key == "ARROW LEFT" else 1))
        elif key in ENTER_KEYS:
            await self.play_selected()
        else:
            return False
        return True

    async def play_selected(self) -> None:
        channel = self.grid.selected_channel
        if channel is not None:
            await self.on_play(channel)

    async def _scroll_to_selection(self) -> None:
        with contextlib.suppress(RuntimeError):  # not on a page yet
            await self.rows.scroll_to(offset=max(0, self.grid.row - 2) * ROW_HEIGHT, duration=120)

    # ---- Drawing --------------------------------------------------------------------

    def _draw(self) -> None:
        grid = self.grid
        self.time_scale.controls = [
            ft.Container(width=CHANNEL_WIDTH + metrics().gap_tiny),
            *self._scale_labels(),
        ]
        if not grid.channels:
            self.message.value, self.status.value = NO_CHANNELS, ""
            self.rows.controls = []
        else:
            self.rows.controls = [self._row(i) for i in range(len(grid.channels))]
            if not grid.enabled:
                self.message.value = NO_GUIDE
            elif grid.matched == 0:
                self.message.value = NO_DATA
            else:
                self.message.value = ""
            self.status.value = (
                f"{grid.matched} of {len(grid.channels)} channels have guide data in this time"
                if grid.enabled
                else ""
            )
        self.add_source.visible = self.message.value in (NO_GUIDE, NO_DATA)
        self._draw_marker()
        with contextlib.suppress(RuntimeError):  # not on a page (tests)
            self.update()

    def _scale_labels(self) -> list[ft.Control]:
        labels: list[ft.Control] = []
        slots = int(WINDOW // (HOUR / 2))
        for i in range(slots):
            at = self.grid.start + i * HOUR / 2
            labels.append(
                ft.Container(
                    ft.Text(clock_time(at), theme_style=ft.TextThemeStyle.TITLE_MEDIUM),
                    expand=30,
                )
            )
        return labels

    def _draw_marker(self) -> None:
        fraction = self.grid.now_fraction()
        if fraction is None or not self.grid.channels:
            self.marker.content = None
            return
        left = round(fraction * 1000)
        parts: list[ft.Control] = []
        if left:
            parts.append(ft.Container(expand=left))
        parts.append(ft.Container(width=3, bgcolor=ft.Colors.PRIMARY))
        if left < 1000:
            parts.append(ft.Container(expand=1000 - left))
        self.marker.content = ft.Row(parts, spacing=0, expand=True)

    def _row(self, index: int) -> ft.Control:
        grid = self.grid
        channel = grid.channels[index]
        row = grid.rows_for(index)
        selected = index == grid.row
        chosen = grid.selected_cell() if selected else None
        return ft.Row(
            [
                ft.Container(
                    ft.Text(
                        channel.name,
                        theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    width=CHANNEL_WIDTH,
                    height=ROW_HEIGHT - metrics().gap_small,
                    padding=ft.Padding.symmetric(horizontal=metrics().gap),
                    alignment=ft.Alignment.CENTER_LEFT,
                    bgcolor=ft.Colors.PRIMARY_CONTAINER if selected else ft.Colors.SURFACE_DIM,
                    border_radius=metrics().radius_small,
                ),
                *[self._cell(index, c, c == chosen) for c in row],
            ],
            spacing=metrics().gap_tiny,
        )

    def _cell(self, index: int, cell: Cell, chosen: bool) -> ft.Control:
        async def click(_: ft.Event[ft.Container]) -> None:
            self.grid.row, self.grid.focus = index, cell.start
            self._draw()
            await self.play_selected()

        prog = cell.programme
        return ft.Container(
            ft.Column(
                [
                    ft.Text(
                        prog.title,
                        theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                        no_wrap=True,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        clock_time(prog.start),
                        theme_style=ft.TextThemeStyle.BODY_SMALL,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                ],
                spacing=0,
                alignment=ft.MainAxisAlignment.CENTER,
            )
            if prog
            else None,
            expand=cell.minutes,
            height=ROW_HEIGHT - metrics().gap_small,
            padding=ft.Padding.symmetric(horizontal=metrics().gap),
            bgcolor=(
                ft.Colors.PRIMARY_CONTAINER
                if chosen
                else ft.Colors.SURFACE_CONTAINER
                if prog
                else None
            ),
            border=ft.Border.all(3, ft.Colors.PRIMARY) if chosen else None,
            border_radius=metrics().radius_small,
            on_click=click if prog else None,
        )
