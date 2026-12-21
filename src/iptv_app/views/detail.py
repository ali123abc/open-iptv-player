"""Movie and series detail screens: artwork, facts and plot, then Play or an episode list."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.detail import MovieDetail, SeriesDetail, format_duration
from iptv_app.theme import metrics
from iptv_core.models import Episode

Play = Callable[[str, str], Awaitable[None]]  # (title, url)
Back = Callable[[], Awaitable[None]]
Star = Callable[[], Awaitable[bool]]  # toggles; returns whether it is a favourite now


def _poster(src: str | None) -> ft.Control:
    placeholder = ft.Container(
        ft.Icon(ft.Icons.MOVIE, size=64, color=ft.Colors.ON_SURFACE_VARIANT),
        width=220,
        height=330,
        bgcolor=ft.Colors.SURFACE_CONTAINER,
        alignment=ft.Alignment.CENTER,
    )
    if not src:
        return placeholder
    return ft.Image(src=src, width=220, height=330, fit=ft.BoxFit.COVER, error_content=placeholder)


class _DetailView(ft.Container):
    """Shared layout: back button and title on top, poster left, text and actions right."""

    def __init__(self, title: str, on_back: Back) -> None:
        async def back(_: ft.Event[ft.IconButton]) -> None:
            await on_back()

        async def star(_: ft.Event[ft.IconButton]) -> None:
            await self.toggle_star()

        self.poster = ft.Container(_poster(None))
        self.facts = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.plot = ft.Text(selectable=True)
        self.message = ft.Text(color=ft.Colors.TERTIARY, visible=False)
        self.actions = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO)
        self.loading = ft.ProgressBar()
        self.on_star: Star | None = None
        self.star = ft.IconButton(visible=False, on_click=star)
        header = ft.Row(
            [
                ft.IconButton(ft.Icons.ARROW_BACK, tooltip="Back", on_click=back),
                ft.Text(
                    title,
                    theme_style=ft.TextThemeStyle.HEADLINE_LARGE,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    tooltip=title,
                    expand=True,
                ),
                self.star,
            ]
        )
        text = ft.Column(
            [self.facts, self.plot, self.message, self.actions], expand=True, spacing=metrics().gap
        )
        super().__init__(
            content=ft.Column(
                [
                    header,
                    self.loading,
                    ft.Row(
                        [self.poster, text],
                        expand=True,
                        spacing=metrics().gap_large,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                ],
                expand=True,
            ),
            padding=metrics().margin,
            expand=True,
        )

    def _show(
        self, poster: str | None, facts: list[str], plot: str | None, error: str | None
    ) -> None:
        self.loading.visible = False
        self.poster.content = _poster(poster)
        self.facts.value = "  ·  ".join(facts)
        self.plot.value = plot or ""
        self.message.value = error or ""
        self.message.visible = bool(error)

    def set_star(self, starred: bool, on_star: Star) -> None:
        """Show the favourite star; ``on_star`` toggles it in the store."""
        self.on_star = on_star
        self.star.visible = True
        self.star.icon = ft.Icons.STAR if starred else ft.Icons.STAR_BORDER
        self.star.tooltip = "Remove from favourites" if starred else "Add to favourites"

    async def toggle_star(self) -> None:
        if self.on_star is not None:
            self.set_star(await self.on_star(), self.on_star)
            self._redraw()

    def _redraw(self) -> None:
        with contextlib.suppress(RuntimeError):  # not on screen any more
            self.update()


class MovieDetailView(_DetailView):
    def __init__(self, detail: MovieDetail, on_play: Play, on_back: Back) -> None:
        super().__init__(detail.movie.name, on_back)
        self.detail = detail
        self.on_play = on_play

        async def play(_: ft.Event[ft.Button]) -> None:
            await self.play()

        # Disabled until the details load, so Play uses the detail's container.
        self.play_button = ft.FilledButton(
            "Play", icon=ft.Icons.PLAY_ARROW, on_click=play, disabled=True
        )
        self.actions.controls = [self.play_button]

    async def play(self) -> None:
        await self.on_play(self.detail.movie.name, self.detail.url())

    async def start(self) -> None:
        await self.detail.load()
        d, info = self.detail, self.detail.info
        self._show(d.poster, d.facts, info.plot if info else None, d.error)
        cast = info.cast if info else None
        director = info.director if info else None
        extra = [ft.Text(f"Cast: {cast}", theme_style=ft.TextThemeStyle.BODY_SMALL)] if cast else []
        extra += (
            [ft.Text(f"Director: {director}", theme_style=ft.TextThemeStyle.BODY_SMALL)]
            if director
            else []
        )
        self.actions.controls = [self.play_button, *extra]
        self.play_button.disabled = False  # playable even when the details failed
        self._redraw()


class SeriesDetailView(_DetailView):
    def __init__(self, detail: SeriesDetail, on_play: Play, on_back: Back) -> None:
        super().__init__(detail.series.name, on_back)
        self.detail = detail
        self.on_play = on_play
        self.seasons = ft.Dropdown(label="Season", width=220, on_select=self._season_chosen)
        self.episodes = ft.ListView(expand=True)

    async def start(self) -> None:
        await self.detail.load()
        d = self.detail
        self._show(d.poster, d.facts, d.plot, d.error)
        self.seasons.options = [
            ft.DropdownOption(key=str(n), text=d.season_label(n)) for n in d.seasons
        ]
        self.seasons.value = str(d.season) if d.season is not None else None
        self.seasons.visible = bool(d.seasons)
        self.actions.controls = [self.seasons, self.episodes]
        self._show_episodes()
        self._redraw()

    def _show_episodes(self) -> None:
        self.episodes.controls = [self._row(e) for e in self.detail.episodes]

    def _row(self, episode: Episode) -> ft.Control:
        d = self.detail

        async def play(_: ft.Event[ft.ListTile]) -> None:
            await self.on_play(d.episode_title(episode), d.url(episode))

        length = format_duration(episode.duration_secs)
        return ft.ListTile(
            leading=ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE),
            title=ft.Text(d.episode_label(episode)),
            subtitle=ft.Text(length) if length else None,
            on_click=play,
        )

    async def _season_chosen(self, _: ft.Event[ft.Dropdown]) -> None:
        if self.seasons.value is not None:
            self.choose(int(self.seasons.value))

    def choose(self, season: int) -> None:
        self.detail.select(season)
        self._show_episodes()
        self._redraw()
