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
from iptv_core.fixtures import COMPETITIONS, Fixture, Highlight, TeamChannel
from iptv_core.models import LiveChannel

ALL = "All football"
BAR_WIDTH = 300
BANNER_HEIGHT = 380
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
    """Day names, and recognised competitions with something on, in the usual order."""
    days = list(dict.fromkeys(day_label(f.start if f.start > now else now, now) for f in fixtures))
    present = {f.competition for f in fixtures}
    comps = [name for name, _ in COMPETITIONS if name in present]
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
    if live:  # one with both teams named first
        return max(live, key=lambda f: (bool(f.home and f.away), f.progress(now)))
    upcoming = [f for f in fixtures if f.start > now]
    return next((f for f in upcoming if f.home and f.away), upcoming[0] if upcoming else None)


class SportsView(ft.Container):
    """Banner for the main match, Upcoming panel, competitions, highlights, then the schedule.

    Room is left for scores, the match clock, the table and club badges (later, from the
    scores service): the banner and cards simply leave them out while there is no data.
    """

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
            width=8,
            height=8,
            border_radius=4,
            bgcolor=ft.Colors.ON_TERTIARY,
            animate_opacity=ft.Animation(700, ft.AnimationCurve.EASE_IN_OUT),
        )
        self.banner = ft.Container(height=BANNER_HEIGHT, expand=2)
        self.upcoming = ft.Container(expand=1, height=BANNER_HEIGHT)
        self.competitions = ft.Row(wrap=True, spacing=metrics().gap_small)
        self.competitions_box = self._section("Top competitions", self.competitions)
        self.teams = ft.Row(spacing=metrics().gap, scroll=ft.ScrollMode.AUTO)
        self.teams_box = ft.Column(visible=False, spacing=metrics().gap_small)
        self.highlights = ft.Row(spacing=metrics().gap, scroll=ft.ScrollMode.AUTO)
        self.highlights_box = ft.Column(visible=False, spacing=metrics().gap_small)
        self.days = ft.Row(wrap=True, spacing=metrics().gap_small)
        self.cards = ft.Column(spacing=metrics().gap_small)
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
                    ft.Row(
                        [self.banner, self.upcoming],
                        spacing=metrics().gap,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    self.competitions_box,
                    self.teams_box,
                    self.highlights_box,
                    self.days,
                    self.cards,
                ],
                expand=True,
                spacing=metrics().gap,
                scroll=ft.ScrollMode.AUTO,
            ),
            padding=metrics().margin,
            expand=True,
        )
        self.teams_box.controls = [
            ft.Text("Team channels", theme_style=ft.TextThemeStyle.TITLE_LARGE),
            self.teams,
        ]
        self.highlights_box.controls = [
            ft.Text("Highlights", theme_style=ft.TextThemeStyle.TITLE_LARGE),
            self.highlights,
        ]

    def _section(self, title: str, body: ft.Control) -> ft.Control:
        return ft.Column(
            [ft.Text(title, theme_style=ft.TextThemeStyle.TITLE_LARGE), body],
            spacing=metrics().gap_small,
            visible=True,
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
        days, comps = choices(result.fixtures, clock())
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
        """One beat: pulse the LIVE dot, float the badges, refresh times."""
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
        self.banner.content = self._banner(hero, now) if hero else None
        self.upcoming.content = self._upcoming_panel(res.fixtures, now) if res.fixtures else None
        days, comps = choices(res.fixtures, now)
        self.competitions.controls = [self._competition(n, n == self.comp) for n in [ALL, *comps]]
        self.competitions_box.visible = bool(comps)
        self.days.controls = self._chips(days, self.day, self._pick_day) if res.fixtures else []
        self.teams.controls = [self._team(t, now) for t in res.teams]
        self.teams_box.visible = bool(res.teams)
        self.highlights.controls = [self._highlight(h, now) for h in res.highlights]
        self.highlights_box.visible = bool(res.highlights)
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
    ) -> list[ft.Control]:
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

        return [chip(n) for n in names]

    def _competition(self, name: str, on: bool) -> ft.Control:
        async def click(_: ft.Event[ft.Container]) -> None:
            await self._pick_comp(name)

        return ft.Container(
            ft.Column(
                [
                    ft.Icon(ft.Icons.SPORTS_SOCCER, color=ft.Colors.PRIMARY if on else None),
                    ft.Text(
                        name,
                        text_align=ft.TextAlign.CENTER,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=metrics().gap_tiny,
            ),
            width=160,
            height=72,
            alignment=ft.Alignment.CENTER,
            padding=metrics().gap_small,
            bgcolor=ft.Colors.PRIMARY_CONTAINER if on else ft.Colors.SURFACE_CONTAINER,
            border=ft.Border.all(1, ft.Colors.PRIMARY if on else ft.Colors.OUTLINE_VARIANT),
            border_radius=metrics().radius,
            animate=ft.Animation(250, ft.AnimationCurve.EASE_OUT),
            on_click=click,
            ink=True,
        )

    async def _pick_day(self, name: str) -> None:
        self.day = name
        await self._draw()

    async def _pick_comp(self, name: str) -> None:
        self.comp = name
        await self._draw()

    def _badge(self, team: str | None, tertiary: bool, size: int) -> ft.Container:
        """Initials in a circle. A club badge picture will take its place when one is known."""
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

    def _banner(self, fixture: Fixture, now: float) -> ft.Control:
        """A stadium made of gradients: floodlit sky, pitch stripes and floodlit glow."""
        live = fixture.on_air(now)
        n = len(fixture.channels)
        status: ft.Control
        if live:
            status = ft.Container(
                ft.Row(
                    [
                        self.dot,
                        ft.Text(
                            "LIVE NOW", weight=ft.FontWeight.W_700, color=ft.Colors.ON_TERTIARY
                        ),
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
        teams: ft.Control
        if fixture.home and fixture.away:
            teams = ft.Row(
                [
                    self._side(fixture.home, False),
                    ft.Text("v", theme_style=ft.TextThemeStyle.DISPLAY_SMALL),
                    self._side(fixture.away, True),
                ],
                spacing=metrics().gap_large,
            )
        else:
            teams = ft.Container()
        fill = ft.Container(
            width=0,
            height=5,
            bgcolor=ft.Colors.PRIMARY,
            border_radius=3,
            animate=ft.Animation(1500, ft.AnimationCurve.EASE_OUT),
        )
        self._fill, self._fill_to = fill, round(BAR_WIDTH * fixture.progress(now))
        bar = ft.Container(
            fill, width=BAR_WIDTH, height=5, bgcolor=ft.Colors.OUTLINE_VARIANT, border_radius=3
        )
        info = ft.Column(
            [
                status,
                ft.Text(
                    fixture.competition if fixture.home else fixture.title,
                    theme_style=ft.TextThemeStyle.HEADLINE_LARGE,
                ),
                *(
                    [
                        ft.Text(
                            fixture.label,
                            theme_style=ft.TextThemeStyle.TITLE_LARGE,
                            color=ft.Colors.ON_SURFACE_VARIANT,
                        )
                    ]
                    if fixture.home and fixture.away
                    else []
                ),
                teams,
                bar if live else ft.Text(f"Kick-off {clock_time(fixture.start)}"),
                ft.Row(
                    [
                        ft.Button(
                            "Watch live" if live else "Watch",
                            icon=ft.Icons.PLAY_ARROW,
                            on_click=self._watcher(fixture),
                        ),
                        ft.Text(
                            f"{n} channel{'s' if n != 1 else ''}",
                            color=ft.Colors.ON_SURFACE_VARIANT,
                        ),
                    ],
                    spacing=metrics().gap,
                ),
            ],
            spacing=metrics().gap_small,
        )
        sky = ft.Container(
            expand=True,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_CENTER,
                end=ft.Alignment.BOTTOM_CENTER,
                colors=[ft.Colors.SURFACE_CONTAINER_HIGHEST, ft.Colors.SURFACE_DIM],
            ),
        )
        beams = ft.Container(
            expand=True,
            gradient=ft.RadialGradient(
                center=ft.Alignment(0.6, -1.0),
                radius=1.1,
                colors=[ft.Colors.with_opacity(0.35, ft.Colors.PRIMARY), ft.Colors.TRANSPARENT],
            ),
        )
        pitch = ft.Container(
            height=BANNER_HEIGHT * 0.4,
            bottom=0,
            left=0,
            right=0,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_CENTER,
                end=ft.Alignment.BOTTOM_CENTER,
                colors=[ft.Colors.TRANSPARENT, ft.Colors.with_opacity(0.3, ft.Colors.PRIMARY)],
            ),
        )
        shade = ft.Container(
            expand=True,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.CENTER_LEFT,
                end=ft.Alignment.CENTER_RIGHT,
                colors=[ft.Colors.with_opacity(0.85, ft.Colors.SURFACE_DIM), ft.Colors.TRANSPARENT],
                stops=[0.0, 0.7],
            ),
        )
        return ft.Container(
            ft.Stack(
                [
                    sky,
                    beams,
                    pitch,
                    shade,
                    ft.Container(info, left=metrics().gap_large, top=metrics().gap_large),
                ],
                expand=True,
            ),
            height=BANNER_HEIGHT,
            border_radius=metrics().radius * 2,
            border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        )

    def _side(self, team: str, tertiary: bool) -> ft.Control:
        return ft.Column(
            [
                self._badge(team, tertiary, 64),
                ft.Text(
                    team,
                    text_align=ft.TextAlign.CENTER,
                    width=140,
                    theme_style=ft.TextThemeStyle.BODY_MEDIUM,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=metrics().gap_tiny,
        )

    def _upcoming_panel(self, fixtures: list[Fixture], now: float) -> ft.Control:
        rows: list[ft.Control] = []
        for f in [x for x in fixtures if x.stop > now][:5]:
            live = f.on_air(now)
            when = f"{day_label(max(f.start, now), now)} · {clock_time(f.start)}"
            rows.append(
                ft.Container(
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.SPORTS_SOCCER, color=ft.Colors.ON_SURFACE_VARIANT),
                            ft.Column(
                                [
                                    ft.Text(
                                        f.label,
                                        theme_style=ft.TextThemeStyle.TITLE_SMALL,
                                        max_lines=2,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        when,
                                        theme_style=ft.TextThemeStyle.BODY_SMALL,
                                        color=ft.Colors.ON_SURFACE_VARIANT,
                                    ),
                                ],
                                expand=True,
                                spacing=0,
                            ),
                            ft.Container(
                                ft.Text(
                                    "Live" if live else "Upcoming",
                                    theme_style=ft.TextThemeStyle.LABEL_SMALL,
                                    color=ft.Colors.ON_TERTIARY
                                    if live
                                    else ft.Colors.ON_SURFACE_VARIANT,
                                ),
                                bgcolor=ft.Colors.TERTIARY
                                if live
                                else ft.Colors.SURFACE_CONTAINER_HIGHEST,
                                border_radius=999,
                                padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                            ),
                        ],
                        spacing=metrics().gap,
                    ),
                    on_click=self._watcher_async(f),
                    ink=True,
                    padding=ft.Padding.symmetric(vertical=metrics().gap_small),
                    border_radius=metrics().radius_small,
                )
            )
        return ft.Container(
            ft.Column(
                [ft.Text("Upcoming events", theme_style=ft.TextThemeStyle.TITLE_LARGE), *rows],
                spacing=metrics().gap_tiny,
                scroll=ft.ScrollMode.AUTO,
            ),
            padding=metrics().gap,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
            border_radius=metrics().radius * 2,
            height=BANNER_HEIGHT,
        )

    def _team(self, item: TeamChannel, now: float) -> ft.Control:
        """A club's own channel: the provider points it at the club's game, so just play it."""

        async def click(_: ft.Event[ft.Container]) -> None:
            await self.on_play(item.channel)

        match = item.next_match
        if match is None:
            note = ""
        elif match.on_air(now):
            note = f"Live: {match.label}"
        else:
            note = f"{day_label(match.start, now)} {clock_time(match.start)}: {match.label}"
        return ft.Container(
            ft.Row(
                [
                    self._badge(item.team, False, 44),
                    ft.Column(
                        [
                            ft.Text(item.team, theme_style=ft.TextThemeStyle.TITLE_MEDIUM),
                            ft.Text(
                                note,
                                theme_style=ft.TextThemeStyle.BODY_SMALL,
                                color=ft.Colors.ON_SURFACE_VARIANT,
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                width=170,
                            ),
                        ],
                        spacing=0,
                    ),
                ],
                spacing=metrics().gap,
            ),
            padding=metrics().gap_small,
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            border=ft.Border.all(1, ft.Colors.TERTIARY) if match and match.on_air(now) else None,
            border_radius=metrics().radius,
            on_click=click,
            ink=True,
        )

    def _highlight(self, item: Highlight, now: float) -> ft.Control:
        async def click(_: ft.Event[ft.Container]) -> None:
            await self.on_play(item.channel)

        on_air = item.start <= now < item.stop
        return ft.Container(
            ft.Column(
                [
                    ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, size=40, color=ft.Colors.PRIMARY),
                    ft.Text(
                        item.title,
                        theme_style=ft.TextThemeStyle.TITLE_SMALL,
                        max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        "On now"
                        if on_air
                        else f"{day_label(item.start, now)} {clock_time(item.start)}",
                        theme_style=ft.TextThemeStyle.BODY_SMALL,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                ],
                spacing=metrics().gap_tiny,
            ),
            width=220,
            padding=metrics().gap,
            gradient=ft.LinearGradient(
                begin=ft.Alignment.TOP_CENTER,
                end=ft.Alignment.BOTTOM_CENTER,
                colors=[ft.Colors.SURFACE_CONTAINER_HIGHEST, ft.Colors.SURFACE_CONTAINER],
            ),
            border_radius=metrics().radius,
            on_click=click,
            ink=True,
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

    def _watcher_async(
        self, fixture: Fixture
    ) -> Callable[[ft.Event[ft.Container]], Awaitable[None]]:
        async def watch(_: ft.Event[ft.Container]) -> None:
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
