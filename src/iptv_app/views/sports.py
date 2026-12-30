"""The Sports tab: football on air and coming up, with a hero card and moving parts.

Rule 6: the page is built from guide data only and an empty guide just shows a message.
Colours are theme roles (rule 7). Animation is plain implicit animation: a pulsing LIVE
dot, floating badges, a progress bar that fills, and cards that slide in one by one.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

import flet as ft

from iptv_app.guide_service import Guide, clock_time
from iptv_app.sports_service import SportsResult, SportsService
from iptv_app.theme import metrics
from iptv_core.fixtures import Fixture
from iptv_core.models import LiveChannel

ALL = "All football"
BAR_WIDTH = 420
STAGGER = 0.06  # seconds between one card sliding in and the next
TICK = 0.8  # seconds between pulses
REFRESH_TICKS = 40  # about every 30 seconds the times are worked out again
NO_GUIDE = "No guide source yet. Add a guide address in Live TV to see upcoming football."
NOTHING = "No football found in the guide for the next two days."
NOTHING_FILTER = "Nothing here. Try another day or competition."

clock = time.time  # replaced in tests


def initials(team: str | None) -> str:
    words = [w for w in (team or "").replace(".", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    return (words[0][:2] if len(words) == 1 else words[0][0] + words[-1][0]).upper()


def starts_in(start: float, at: float) -> str:
    """``Starts in 25 min``, ``Starts in 2 h 10 min``, or ``Kick-off 19:45`` when far off."""
    minutes = round((start - at) / 60)
    if minutes <= 0:
        return "Starting now"
    if minutes < 60:
        return f"Starts in {minutes} min"
    if minutes < 6 * 60:
        return f"Starts in {minutes // 60} h {minutes % 60:02d} min"
    return f"Kick-off {clock_time(start)}"


def day_label(at: float, now: float) -> str:
    try:
        day, today = datetime.fromtimestamp(at).date(), datetime.fromtimestamp(now).date()
    except (OSError, OverflowError, ValueError):
        return ""
    gap = (day - today).days
    if gap <= 0:
        return "Today"
    return "Tomorrow" if gap == 1 else day.strftime("%A")


def choices(fixtures: list[Fixture], now: float) -> tuple[list[str], list[str]]:
    """Day names and competition names present in ``fixtures``, in order."""
    days = list(dict.fromkeys(day_label(f.start if f.start > now else now, now) for f in fixtures))
    comps = sorted({f.competition for f in fixtures})
    return days, comps


def select(fixtures: list[Fixture], now: float, day: str, comp: str) -> list[Fixture]:
    return [
        f
        for f in fixtures
        if day_label(f.start if f.start > now else now, now) == day
        and (comp == ALL or f.competition == comp)
    ]


def hero_of(fixtures: list[Fixture], now: float) -> Fixture | None:
    """A match on air if there is one (the one furthest on), otherwise the next to start."""
    live = [f for f in fixtures if f.on_air(now)]
    if live:
        return max(live, key=lambda f: f.progress(now))
    return next((f for f in fixtures if f.start > now), None)


class SportsView(ft.Container):
    def __init__(
        self,
        service: SportsService,
        on_play: Callable[[LiveChannel], Awaitable[None]],
        on_guide_source: Callable[[], None],
    ) -> None:
        self.service = service
        self.on_play = on_play
        self.result = SportsResult()
        self.day = "Today"
        self.comp = ALL
        self._loads = 0
        self._ticker: asyncio.Task[None] | None = None
        self._pulse = False
        self._tick_count = 0

        self.message = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.add_source = ft.Button(
            "Add a guide address",
            icon=ft.Icons.EVENT_NOTE,
            visible=False,
            on_click=lambda _: on_guide_source(),
        )
        self.dot = ft.Container(
            width=10,
            height=10,
            border_radius=5,
            bgcolor=ft.Colors.ON_TERTIARY,
            animate_opacity=ft.Animation(700, ft.AnimationCurve.EASE_IN_OUT),
        )
        self.hero = ft.Container()
        self.filters = ft.Column(spacing=metrics().gap_small)
        self.cards = ft.ListView(expand=True, spacing=metrics().gap_small)
        self._floaters: list[ft.Container] = []
        self._fill: ft.Container | None = None
        self._fill_to = 0
        self._times: list[tuple[ft.Text, Fixture]] = []
        super().__init__(
            content=ft.Column(
                [
                    ft.Text("Sports", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
                    self.message,
                    self.add_source,
                    self.hero,
                    self.filters,
                    self.cards,
                ],
                expand=True,
                spacing=metrics().gap,
            ),
            padding=metrics().margin,
            expand=True,
        )

    # ---- Lifecycle ------------------------------------------------------------------

    async def open(self) -> None:
        await self._load()
        self._start_ticker()

    async def guide_updated(self, guide: Guide | None) -> None:
        self.service.forget()
        if self._ticker is not None:  # only once the tab has been opened
            await self._load()

    def close(self) -> None:
        if self._ticker:
            self._ticker.cancel()
            self._ticker = None

    async def _load(self) -> None:
        self._loads += 1
        mine = self._loads
        result = await self.service.load()
        if mine != self._loads:
            return
        self.result = result
        now = clock()
        days, comps = choices(result.fixtures, now)
        if self.day not in days and days:
            self.day = days[0]
        if self.comp != ALL and self.comp not in comps:
            self.comp = ALL
        await self._draw()

    # ---- Animation ------------------------------------------------------------------

    def _start_ticker(self) -> None:
        self.close()
        self._ticker = asyncio.create_task(self._run_ticker())

    async def _run_ticker(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                _ = self.page  # raises once this tab has left the screen
            except RuntimeError:
                self._ticker = None
                return
            await self.tick()

    async def tick(self) -> None:
        """One beat: pulse the LIVE dot, float the badges, and now and then refresh times."""
        self._pulse = not self._pulse
        self.dot.opacity = 0.25 if self._pulse else 1.0
        for i, floater in enumerate(self._floaters):
            floater.offset = ft.Offset(0, -0.07 if self._pulse != bool(i % 2) else 0)
        self._tick_count += 1
        if self._tick_count % REFRESH_TICKS == 0:
            await self._draw(animate=False)
            return
        with contextlib.suppress(RuntimeError):
            self.update()

    async def _slide_in(self, items: list[ft.Control]) -> None:
        """Cards start faded and to the left, then settle one after another."""
        with contextlib.suppress(RuntimeError):
            self.update()
        if self._fill is not None:  # the bar grows from empty to where the match is
            self._fill.width = self._fill_to
            with contextlib.suppress(RuntimeError):
                self._fill.update()
        for item in items:
            await asyncio.sleep(STAGGER)
            item.opacity = 1
            item.offset = ft.Offset(0, 0)
            with contextlib.suppress(RuntimeError):
                item.update()

    # ---- Drawing --------------------------------------------------------------------

    async def _draw(self, animate: bool = True) -> None:
        res, now = self.result, clock()
        self.add_source.visible = not res.has_guide
        self._floaters, self._times, self._fill = [], [], None
        if not res.has_guide:
            self.message.value = NO_GUIDE
        elif not res.fixtures:
            self.message.value = NOTHING
        else:
            self.message.value = ""
        hero = hero_of(res.fixtures, now)
        self.hero.content = self._hero(hero, now) if hero else None
        days, comps = choices(res.fixtures, now)
        self.filters.controls = (
            [
                self._chips([ALL, *comps], self.comp, self._pick_comp),
                self._chips(days, self.day, self._pick_day),
            ]
            if res.fixtures
            else []
        )
        shown = select(res.fixtures, now, self.day, self.comp)
        if res.fixtures and not shown:
            self.message.value = NOTHING_FILTER
        cards = [self._card(f, now, animate) for f in shown]
        self.cards.controls = cards
        if animate:
            await self._slide_in(cards)
        else:
            with contextlib.suppress(RuntimeError):
                self.update()

    def _chips(
        self, names: list[str], current: str, pick: Callable[[str], Awaitable[None]]
    ) -> ft.Row:
        def chip(name: str) -> ft.Control:
            async def click(_: ft.Event[ft.Container]) -> None:
                await pick(name)

            on = name == current
            return ft.Container(
                ft.Text(name, color=ft.Colors.ON_PRIMARY if on else ft.Colors.ON_SURFACE_VARIANT),
                padding=ft.Padding.symmetric(
                    horizontal=metrics().gap, vertical=metrics().gap_small
                ),
                border_radius=999,
                bgcolor=ft.Colors.PRIMARY if on else ft.Colors.SURFACE_CONTAINER,
                animate=ft.Animation(250, ft.AnimationCurve.EASE_OUT),
                on_click=click,
                ink=True,
            )

        return ft.Row([chip(n) for n in names], wrap=True, spacing=metrics().gap_small)

    async def _pick_day(self, name: str) -> None:
        self.day = name
        await self._draw()

    async def _pick_comp(self, name: str) -> None:
        self.comp = name
        await self._draw()

    def _badge(self, team: str | None, tertiary: bool, size: int) -> ft.Container:
        badge = ft.Container(
            ft.Text(
                initials(team),
                theme_style=ft.TextThemeStyle.TITLE_LARGE,
                weight=ft.FontWeight.W_700,
                color=ft.Colors.ON_TERTIARY if tertiary else ft.Colors.ON_PRIMARY,
            ),
            width=size,
            height=size,
            border_radius=size // 2,
            alignment=ft.Alignment.CENTER,
            bgcolor=ft.Colors.TERTIARY if tertiary else ft.Colors.PRIMARY,
            animate_offset=ft.Animation(1400, ft.AnimationCurve.EASE_IN_OUT),
            offset=ft.Offset(0, 0),
        )
        self._floaters.append(badge)
        return badge

    def _hero(self, fixture: Fixture, now: float) -> ft.Control:
        live = fixture.on_air(now)
        teams = fixture.home and fixture.away

        def side(team: str | None, tertiary: bool) -> ft.Control:
            return ft.Column(
                [
                    self._badge(team, tertiary, 84),
                    ft.Text(
                        team or "",
                        theme_style=ft.TextThemeStyle.TITLE_LARGE,
                        text_align=ft.TextAlign.CENTER,
                        width=200,
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            )

        status: ft.Control
        if live:
            status = ft.Container(
                ft.Row(
                    [
                        self.dot,
                        ft.Text("LIVE", weight=ft.FontWeight.W_700, color=ft.Colors.ON_TERTIARY),
                    ],
                    spacing=metrics().gap_small,
                    tight=True,
                ),
                bgcolor=ft.Colors.TERTIARY,
                border_radius=999,
                padding=ft.Padding.symmetric(horizontal=metrics().gap, vertical=metrics().gap_tiny),
            )
        else:
            status = ft.Text(
                starts_in(fixture.start, now), color=ft.Colors.PRIMARY, weight=ft.FontWeight.W_700
            )
        title = (
            ft.Row(
                [
                    side(fixture.home, False),
                    ft.Column(
                        [
                            ft.Text("v", theme_style=ft.TextThemeStyle.DISPLAY_SMALL),
                            ft.Text(fixture.competition, color=ft.Colors.ON_SURFACE_VARIANT),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    side(fixture.away, True),
                ],
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=metrics().gap_large,
            )
            if teams
            else ft.Text(fixture.title, theme_style=ft.TextThemeStyle.HEADLINE_MEDIUM)
        )
        bar = ft.Container(
            ft.Container(
                width=0,
                height=6,
                bgcolor=ft.Colors.PRIMARY,
                border_radius=3,
                animate=ft.Animation(1500, ft.AnimationCurve.EASE_OUT),
            ),
            width=BAR_WIDTH,
            height=6,
            bgcolor=ft.Colors.OUTLINE_VARIANT,
            border_radius=3,
        )
        fill = bar.content
        assert isinstance(fill, ft.Container)
        self._fill, self._fill_to = fill, round(BAR_WIDTH * fixture.progress(now))
        n = len(fixture.channels)
        return ft.Container(
            ft.Column(
                [
                    ft.Row(
                        [
                            status,
                            ft.Text(
                                f"{clock_time(fixture.start)}  ·  {fixture.competition}",
                                color=ft.Colors.ON_SURFACE_VARIANT,
                            ),
                        ],
                        spacing=metrics().gap,
                    ),
                    title,
                    ft.Row(
                        [
                            bar if live else ft.Container(),
                            ft.Container(expand=True),
                            ft.Text(
                                f"{n} channel{'s' if n != 1 else ''}",
                                color=ft.Colors.ON_SURFACE_VARIANT,
                            ),
                            ft.Button(
                                "Watch", icon=ft.Icons.PLAY_ARROW, on_click=self._watcher(fixture)
                            ),
                        ],
                        spacing=metrics().gap,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=metrics().gap,
            ),
            padding=metrics().gap_large,
            border_radius=metrics().radius * 2,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.CENTER_LEFT,
                end=ft.Alignment.CENTER_RIGHT,
                colors=[ft.Colors.PRIMARY_CONTAINER, ft.Colors.SURFACE_CONTAINER],
            ),
            border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        )

    def _card(self, fixture: Fixture, now: float, animate: bool) -> ft.Control:
        live = fixture.on_air(now)
        when = ft.Text(
            "LIVE" if live else clock_time(fixture.start),
            theme_style=ft.TextThemeStyle.TITLE_LARGE,
            color=ft.Colors.TERTIARY if live else ft.Colors.ON_SURFACE,
        )
        sub = ft.Text(
            f"{round(fixture.progress(now) * 100)}% played"
            if live
            else starts_in(fixture.start, now),
            theme_style=ft.TextThemeStyle.BODY_SMALL,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self._times.append((sub, fixture))
        n = len(fixture.channels)
        return ft.Container(
            ft.Row(
                [
                    ft.Column([when, sub], width=110, spacing=0),
                    ft.Column(
                        [
                            ft.Text(
                                fixture.label,
                                theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                                no_wrap=True,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                f"{fixture.competition}  ·  {n} channel{'s' if n != 1 else ''}",
                                theme_style=ft.TextThemeStyle.BODY_SMALL,
                                color=ft.Colors.ON_SURFACE_VARIANT,
                            ),
                        ],
                        expand=True,
                        spacing=0,
                    ),
                    ft.Button("Watch", icon=ft.Icons.PLAY_ARROW, on_click=self._watcher(fixture)),
                ],
                spacing=metrics().gap,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(horizontal=metrics().gap, vertical=metrics().gap_small),
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border_radius=metrics().radius,
            border=ft.Border.all(1, ft.Colors.TERTIARY) if live else None,
            opacity=0 if animate else 1,
            offset=ft.Offset(-0.04, 0) if animate else ft.Offset(0, 0),
            animate_opacity=ft.Animation(450, ft.AnimationCurve.EASE_OUT),
            animate_offset=ft.Animation(450, ft.AnimationCurve.EASE_OUT),
        )

    # ---- Playing --------------------------------------------------------------------

    def _watcher(self, fixture: Fixture) -> Callable[[ft.Event[ft.Button]], Awaitable[None]]:
        async def watch(_: ft.Event[ft.Button]) -> None:
            await self.watch(fixture)

        return watch

    async def watch(self, fixture: Fixture) -> None:
        """One channel plays at once; several are offered in a short list."""
        if len(fixture.channels) == 1:
            await self.on_play(fixture.channels[0])
            return
        dialog = ft.AlertDialog(title=ft.Text(f"Watch {fixture.label}"))

        def option(channel: LiveChannel) -> ft.Control:
            async def click(_: ft.Event[ft.TextButton]) -> None:
                dialog.open = False
                with contextlib.suppress(RuntimeError):
                    dialog.update()
                await self.on_play(channel)

            return ft.TextButton(channel.name, icon=ft.Icons.LIVE_TV, on_click=click)

        dialog.content = ft.Column(
            [option(c) for c in fixture.channels[:10]], tight=True, scroll=ft.ScrollMode.AUTO
        )
        self._open_dialog(dialog)

    def _open_dialog(self, dialog: ft.AlertDialog) -> None:
        with contextlib.suppress(RuntimeError):  # not on a page
            self.page.show_dialog(dialog)
