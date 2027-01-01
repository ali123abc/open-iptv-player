"""Movie and series detail screens: artwork, facts and plot, then Play or an episode list."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.detail import MovieDetail, SeriesDetail, format_clock, format_duration, next_episode
from iptv_app.playback import NextUp
from iptv_app.theme import metrics
from iptv_core.models import Episode
from iptv_core.progress import Progress, ProgressStore, episode_key, movie_key

# (title, url), plus key=, start= and next_up= when they apply
Play = Callable[..., Awaitable[None]]
Back = Callable[[], Awaitable[None]]
MARK_WATCHED = "Mark as watched"
MARK_UNWATCHED = "Mark as unwatched"
Download = Callable[[], Awaitable[None]]
EpisodeDownload = Callable[[Episode], Awaitable[None]]
EpisodesDownload = Callable[[list[Episode]], Awaitable[None]]
Star = Callable[[], Awaitable[bool]]  # toggles; returns whether it is a favourite now


POSTER_WIDTH, POSTER_HEIGHT = 240, 360
BACKDROP_HEIGHT = 480
TEXT_WIDTH = 720
LONG_TITLE = 28  # characters: longer names get a smaller style


def _poster(src: str | None) -> ft.Control:
    placeholder = ft.Container(
        ft.Icon(ft.Icons.MOVIE_OUTLINED, size=64, color=ft.Colors.ON_SURFACE_VARIANT),
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        alignment=ft.Alignment.CENTER,
    )
    return ft.Container(
        ft.Image(src=src, fit=ft.BoxFit.COVER, error_content=placeholder) if src else placeholder,
        width=POSTER_WIDTH,
        height=POSTER_HEIGHT,
        border_radius=metrics().radius,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )


def _backdrop(src: str, shade: float) -> ft.Control:
    """Wide artwork that fades from ``shade`` (0 to 1) into the page colour."""
    top = ft.Colors.with_opacity(shade, ft.Colors.SURFACE)
    return ft.Stack(
        [
            ft.Image(
                src=src,
                fit=ft.BoxFit.COVER,
                left=0,
                right=0,
                top=0,
                bottom=0,
                error_content=ft.Container(),
            ),
            ft.Container(
                gradient=ft.LinearGradient(
                    colors=[top, ft.Colors.SURFACE],
                    begin=ft.Alignment.TOP_CENTER,
                    end=ft.Alignment.BOTTOM_CENTER,
                ),
                left=0,
                right=0,
                top=0,
                bottom=-1,  # no hairline of artwork along the edge
            ),
        ],
    )


class _DetailView(ft.Container):
    """Shared layout: back and star on top, poster left, title, facts and actions right.

    ``list_below`` is for series: the text starts at the top and leaves the rest of the
    height to the episodes. A movie sits at the bottom, under its artwork.
    """

    list_below = False

    def __init__(self, title: str, on_back: Back) -> None:
        async def back(_: ft.Event[ft.IconButton]) -> None:
            await on_back()

        async def star(_: ft.Event[ft.IconButton]) -> None:
            await self.toggle_star()

        self.backdrop = ft.Container(left=0, right=0, top=0, height=BACKDROP_HEIGHT, visible=False)
        self.poster = ft.Container(_poster(None))
        self.facts = ft.Text(
            theme_style=ft.TextThemeStyle.BODY_LARGE, color=ft.Colors.ON_SURFACE_VARIANT
        )
        self.plot = ft.Text(
            theme_style=ft.TextThemeStyle.BODY_LARGE,
            # Selectable text always takes up max_lines, so a series plot isn't selectable.
            selectable=not self.list_below,
            max_lines=4 if self.list_below else None,
            overflow=ft.TextOverflow.ELLIPSIS if self.list_below else None,
        )
        self.message = ft.Text(color=ft.Colors.TERTIARY, visible=False)
        self.actions = ft.Column(expand=self.list_below, spacing=metrics().gap)
        self.loading = ft.ProgressBar()
        self.on_star: Star | None = None
        self.star = ft.IconButton(visible=False, on_click=star, bgcolor=ft.Colors.SURFACE_CONTAINER)
        styles = ft.TextThemeStyle
        self.name = ft.Text(
            title,
            theme_style=styles.HEADLINE_LARGE if len(title) > LONG_TITLE else styles.DISPLAY_LARGE,
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
            tooltip=title,
        )
        header = ft.Row(
            [
                ft.IconButton(
                    ft.Icons.ARROW_BACK,
                    tooltip="Back",
                    on_click=back,
                    bgcolor=ft.Colors.SURFACE_CONTAINER,
                ),
                self.star,
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        )
        text = ft.Column(
            [
                self.name,
                self.facts,
                ft.Container(self.plot, max_width=TEXT_WIDTH),
                self.message,
                self.actions,
            ],
            expand=True,
            alignment=ft.MainAxisAlignment.START if self.list_below else ft.MainAxisAlignment.END,
            scroll=None if self.list_below else ft.ScrollMode.AUTO,
            spacing=metrics().gap,
        )
        page = ft.Column(
            [
                header,
                self.loading,
                ft.Row(
                    [self.poster, text],
                    expand=True,
                    spacing=metrics().gap_large * 2,
                    vertical_alignment=ft.CrossAxisAlignment.START
                    if self.list_below
                    else ft.CrossAxisAlignment.END,
                ),
            ],
            expand=True,
            spacing=metrics().gap_large,
        )
        super().__init__(
            content=ft.Stack(
                [self.backdrop, ft.Container(page, padding=metrics().margin)], expand=True
            ),
            expand=True,
        )

    def _show(
        self,
        poster: str | None,
        backdrop: str | None,
        facts: list[str],
        plot: str | None,
        error: str | None,
    ) -> None:
        self.loading.visible = False
        self.poster.content = _poster(poster)
        shade = 0.75 if self.list_below else 0.1  # darker where text sits on the artwork
        self.backdrop.content = _backdrop(backdrop, shade) if backdrop else None
        self.backdrop.visible = bool(backdrop)
        self.facts.value = "  ·  ".join(facts)
        self.facts.visible = bool(facts)
        self.plot.value = plot or ""
        self.plot.visible = bool(plot)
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
    def __init__(
        self,
        detail: MovieDetail,
        on_play: Play,
        on_back: Back,
        progress: ProgressStore | None = None,
        on_download: Download | None = None,
    ) -> None:
        super().__init__(detail.movie.name, on_back)
        self.detail = detail
        self.on_play = on_play
        self.on_download = on_download
        self.store = progress
        self.saved: Progress | None = None
        self.watched = False

        async def play(_: ft.Event[ft.Button]) -> None:
            await self.play()

        async def toggle_watched(_: ft.Event[ft.OutlinedButton]) -> None:
            await self.toggle_watched()

        async def start_over(_: ft.Event[ft.Button]) -> None:
            await self.play(from_start=True)

        # Disabled until the details load, so Play uses the detail's container.
        self.play_button = ft.FilledButton(
            "Play", icon=ft.Icons.PLAY_ARROW, on_click=play, disabled=True, height=48
        )
        self.start_over_button = ft.OutlinedButton(
            "Start over", icon=ft.Icons.REPLAY, on_click=start_over, visible=False, height=48
        )
        self.watched_button = ft.OutlinedButton(
            MARK_WATCHED,
            icon=ft.Icons.CHECK_CIRCLE_OUTLINE,
            on_click=toggle_watched,
            visible=progress is not None,
            height=48,
        )
        self.download_button = ft.OutlinedButton(
            "Download",
            icon=ft.Icons.DOWNLOAD,
            on_click=self._download,
            visible=on_download is not None,
            height=48,
        )
        self.actions.controls = [self._buttons()]

    async def _download(self, _: ft.Event[ft.OutlinedButton]) -> None:
        if self.on_download is not None:
            await self.on_download()
            self.download_button.content = "Added to Downloads"
            self.download_button.disabled = True
            self._redraw()

    def _buttons(self) -> ft.Control:
        return ft.Row(
            [self.play_button, self.start_over_button, self.watched_button, self.download_button],
            spacing=metrics().gap_small,
            wrap=True,
        )

    async def refresh_progress(self) -> None:
        """Relabel Play as Resume when a saved position exists."""
        self.saved = None
        key = movie_key(self.detail.movie.stream_id)
        if self.store is not None:
            self.saved = await self.store.get(key)
            self.watched = await self.store.is_watched(key)
        self.watched_button.content = MARK_UNWATCHED if self.watched else MARK_WATCHED
        self.watched_button.icon = (
            ft.Icons.CHECK_CIRCLE if self.watched else ft.Icons.CHECK_CIRCLE_OUTLINE
        )
        if self.saved is not None:
            self.play_button.content = f"Resume from {format_clock(self.saved.position)}"
        else:
            self.play_button.content = "Play"
        self.start_over_button.visible = self.saved is not None
        with contextlib.suppress(RuntimeError):  # not on screen
            self.play_button.update()
            self.start_over_button.update()
            self.watched_button.update()

    async def toggle_watched(self) -> None:
        """Tick the film as watched (off Continue watching), or clear it as if never played."""
        if self.store is None:
            return
        key = movie_key(self.detail.movie.stream_id)
        if self.watched:
            await self.store.mark_unwatched(key)
        else:
            await self.store.mark_watched(key)
        await self.refresh_progress()

    async def resume(self) -> None:
        """Play from the saved position (from the start if none is saved)."""
        await self.play()

    async def play(self, from_start: bool = False) -> None:
        title, url = self.detail.movie.name, self.detail.url()
        if self.store is None:
            await self.on_play(title, url)
            return
        start = 0.0 if from_start or self.saved is None else self.saved.position
        await self.on_play(title, url, key=movie_key(self.detail.movie.stream_id), start=start)

    async def start(self) -> None:
        await self.detail.load()
        d, info = self.detail, self.detail.info
        self._show(d.poster, d.backdrop, d.facts, info.plot if info else None, d.error)
        cast = info.cast if info else None
        director = info.director if info else None
        people = [f"Cast: {cast}"] if cast else []
        people += [f"Director: {director}"] if director else []
        await self.refresh_progress()
        self.actions.controls = [
            self._buttons(),
            *(ft.Text(line, color=ft.Colors.ON_SURFACE_VARIANT) for line in people),
        ]
        self.play_button.disabled = False  # playable even when the details failed
        self._redraw()


class SeriesDetailView(_DetailView):
    list_below = True

    def __init__(
        self,
        detail: SeriesDetail,
        on_play: Play,
        on_back: Back,
        progress: ProgressStore | None = None,
        on_download: EpisodeDownload | None = None,
        on_download_many: EpisodesDownload | None = None,
    ) -> None:
        super().__init__(detail.series.name, on_back)
        self.detail = detail
        self.on_play = on_play
        self.on_download = on_download
        self.on_download_many = on_download_many
        self.download_season = ft.OutlinedButton(
            icon=ft.Icons.DOWNLOAD, on_click=self._download_season, visible=False, height=40
        )
        self.download_all = ft.OutlinedButton(
            icon=ft.Icons.DOWNLOAD, on_click=self._download_all, visible=False, height=40
        )
        self.store = progress
        self.saved: dict[str, Progress] = {}
        self.watched: set[str] = set()
        self.seasons = ft.Dropdown(
            label="Season",
            width=220,
            border_radius=metrics().radius,
            border_color=ft.Colors.OUTLINE,
            on_select=self._season_chosen,
        )
        self.episodes = ft.ListView(expand=True)

    async def start(self) -> None:
        await self.detail.load()
        d = self.detail
        self._show(d.poster, d.backdrop, d.facts, d.plot, d.error)
        self.seasons.options = [
            ft.DropdownOption(key=str(n), text=d.season_label(n)) for n in d.seasons
        ]
        self.seasons.value = str(d.season) if d.season is not None else None
        self.seasons.visible = bool(d.seasons)
        self.actions.controls = [
            ft.Row([self.seasons, self.download_season, self.download_all], wrap=True),
            self.episodes,
        ]
        await self.refresh_progress()
        self._show_episodes()
        self._redraw()

    async def refresh_progress(self) -> None:
        """Mark episodes that were started, so they resume where they stopped."""
        if self.store is None:
            return
        keys = {episode_key(e.id) for e in self.detail.episodes}
        self.saved = {p.key: p for p in await self.store.recent(limit=400) if p.key in keys}
        self.watched = await self.store.watched_among(sorted(keys))
        self._show_episodes()
        self._redraw()

    async def toggle_watched(self, episode: Episode) -> None:
        """Tick one episode as watched, or clear it as if never played."""
        if self.store is None:
            return
        key = episode_key(episode.id)
        if key in self.watched:
            await self.store.mark_unwatched(key)
        else:
            await self.store.mark_watched(key)
        await self.refresh_progress()

    async def resume(self) -> None:
        """Play the episode that was watched last, from where it stopped."""
        info = self.detail.info
        if self.store is None or info is None:
            return
        episodes = {episode_key(e.id): e for n in info.season_numbers for e in info.episodes_in(n)}
        for saved in await self.store.recent(limit=400):  # newest first
            if saved.key in episodes:
                self.saved[saved.key] = saved
                await self._play_episode(episodes[saved.key])
                return

    def _all_episodes(self) -> list[Episode]:
        info = self.detail.info
        return [e for n in info.season_numbers for e in info.episodes_in(n)] if info else []

    def _show_episodes(self) -> None:
        self.episodes.controls = [self._row(e) for e in self.detail.episodes]
        here, everything = self.detail.episodes, self._all_episodes()
        show = self.on_download_many is not None and bool(here)
        self.download_season.visible = show
        self.download_season.content = f"Download season ({len(here)})"
        self.download_all.visible = show and len(everything) > len(here)
        self.download_all.content = f"Download all ({len(everything)})"

    async def _download_season(self, _: ft.Event[ft.OutlinedButton]) -> None:
        await self._download_many(self.detail.episodes)

    async def _download_all(self, _: ft.Event[ft.OutlinedButton]) -> None:
        await self._download_many(self._all_episodes())

    async def _download_many(self, episodes: list[Episode]) -> None:
        if self.on_download_many is not None and episodes:
            await self.on_download_many(episodes)

    def _row(self, episode: Episode) -> ft.Control:
        d = self.detail

        key = episode_key(episode.id)
        saved = self.saved.get(key)

        async def play(_: ft.Event[ft.ListTile], from_start: bool = False) -> None:
            await self._play_episode(episode, from_start)

        async def start_over(_: ft.Event[ft.IconButton]) -> None:
            await play(_, from_start=True)

        async def download(e: ft.Event[ft.IconButton]) -> None:
            if self.on_download is not None:
                await self.on_download(episode)
                e.control.icon = ft.Icons.DOWNLOAD_DONE
                e.control.tooltip = "Added to Downloads"
                e.control.disabled = True
                e.control.update()

        is_watched = key in self.watched

        async def toggle(_: ft.Event[ft.IconButton]) -> None:
            await self.toggle_watched(episode)

        buttons: list[ft.Control] = []
        if saved is not None:
            buttons.append(
                ft.IconButton(ft.Icons.REPLAY, tooltip="Start over", on_click=start_over)
            )
        if self.store is not None:
            buttons.append(
                ft.IconButton(
                    ft.Icons.REMOVE_DONE if is_watched else ft.Icons.DONE,
                    tooltip=MARK_UNWATCHED if is_watched else MARK_WATCHED,
                    on_click=toggle,
                )
            )
        if self.on_download is not None:
            buttons.append(ft.IconButton(ft.Icons.DOWNLOAD, tooltip="Download", on_click=download))
        length = format_duration(episode.duration_secs)
        if saved is not None:
            resume = f"Resume from {format_clock(saved.position)}"
            length = f"{resume} · {length}" if length else resume
        return ft.ListTile(
            leading=(
                ft.Icon(ft.Icons.CHECK_CIRCLE, color=ft.Colors.PRIMARY, tooltip="Watched")
                if is_watched
                else ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE)
            ),
            title=ft.Text(
                d.episode_label(episode),
                theme_style=ft.TextThemeStyle.TITLE_MEDIUM,
                no_wrap=True,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            margin=ft.Margin.only(bottom=metrics().gap_small),
            subtitle=ft.Text(length) if length else None,
            trailing=ft.Row(buttons, tight=True) if buttons else None,
            on_click=play,
        )

    async def _play_episode(self, episode: Episode, from_start: bool = False) -> None:
        d = self.detail
        following = next_episode(d.info, episode) if d.info is not None else None
        next_up = None
        if following is not None:

            async def play_next() -> None:
                await self._play_episode(following, from_start=True)

            next_up = NextUp(d.episode_title(following), play_next)
        title, url = d.episode_title(episode), d.url(episode)
        if self.store is None:
            await self.on_play(title, url, next_up=next_up)
            return
        key = episode_key(episode.id)
        saved = self.saved.get(key)
        start = 0.0 if from_start or saved is None else saved.position
        await self.on_play(title, url, next_up=next_up, key=key, start=start)

    async def _season_chosen(self, _: ft.Event[ft.Dropdown]) -> None:
        if self.seasons.value is not None:
            self.choose(int(self.seasons.value))

    def choose(self, season: int) -> None:
        self.detail.select(season)
        self._show_episodes()
        self._redraw()
