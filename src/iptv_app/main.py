"""App entry point: Live TV, Movies and Series for the saved account, or sign-in."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

import flet as ft
import httpx

from iptv_app.channel_order import ChannelRing, ChannelSwitcher
from iptv_app.detail import MovieDetail, SeriesDetail
from iptv_app.football_service import FootballNow
from iptv_app.global_search import GlobalSearch
from iptv_app.guide_grid import GuideGrid
from iptv_app.guide_service import Guide, show_now_next
from iptv_app.live_browser import RECENT, FootballRunner, LiveBrowser
from iptv_app.movies_home import MoviesHome
from iptv_app.playback import LIVE_MPV_OPTIONS, NextUp, OneStream
from iptv_app.sports_service import SportsService
from iptv_app.theme import THEMES, apply_theme, find_theme
from iptv_app.views.detail import MovieDetailView, SeriesDetailView
from iptv_app.views.downloads import DownloadsView
from iptv_app.views.guide import GuideView
from iptv_app.views.live import LiveView
from iptv_app.views.parts import side_rail
from iptv_app.views.player import PlayerView
from iptv_app.views.search import SearchView
from iptv_app.views.settings import SettingsView
from iptv_app.views.sign_in import sign_in_view
from iptv_app.views.sports import SportsView
from iptv_app.views.vod import VodView
from iptv_app.vod_browser import VodBrowser, VodKind
from iptv_core import Credentials, XtreamClient, favourites
from iptv_core.cache import Catalogue, default_path
from iptv_core.diagnostics import RecentLog, report
from iptv_core.downloads import Download, DownloadManager, DownloadStore
from iptv_core.downloads import default_db_path as downloads_db_path
from iptv_core.downloads import default_folder as downloads_folder
from iptv_core.filters import CatalogueFilter
from iptv_core.football import LiveChecker, stream_is_live
from iptv_core.guide import GuideStore
from iptv_core.languages import is_known, mpv_language_options
from iptv_core.models import Episode, LiveChannel, Movie, Series
from iptv_core.progress import ProgressStore
from iptv_core.progress import default_path as progress_path
from iptv_core.recents import Recents
from iptv_core.scores import ScoresClient, check_service
from iptv_core.secrets import (
    SecretStoreError,
    clear_credentials,
    load_credentials,
    load_guide_url,
    load_scores_key,
    save_credentials,
    save_guide_url,
    save_scores_key,
)
from iptv_core.settings import Settings, load_settings, save_settings
from iptv_core.updates import check as check_updates
from iptv_core.version import __version__

log = logging.getLogger(__name__)
RECENT_LOG = RecentLog()


def episode_note(item: Movie | Series, title: str) -> str | None:
    """The episode part of a player title (``"Series: 3. Name"``), for Recently watched."""
    if isinstance(item, Series) and ": " in title:
        return title.split(": ", 1)[1]
    return None


class SwitchDropped(Exception):
    """A channel switch was given up before its stream opened."""


class App:
    live_view: LiveView | None = None  # class defaults: tests build App without __init__
    _football: FootballNow | None = None
    _football_http: httpx.AsyncClient | None = None
    downloads: DownloadManager | None = None  # class default: tests build App without __init__

    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.mini: PlayerView | None = None
        self.live_channel: LiveChannel | None = None
        self._clipboard: ft.Clipboard | None = None
        self.settings: Settings = load_settings()
        self.client: XtreamClient | None = None
        self.catalogue: Catalogue | None = None
        self.favourites: favourites.Favourites | None = None
        self.recents: Recents | None = None
        self.guide: Guide | None = None
        self.has_scores_key = False
        self.progress: ProgressStore | None = None
        self._downloads_store: DownloadStore | None = None
        self._downloads_http: httpx.AsyncClient | None = None
        self._football: FootballNow | None = None
        self._football_http: httpx.AsyncClient | None = None
        self.downloads_view: DownloadsView | None = None
        self._refresh_task: asyncio.Task[None] | None = None
        self._guide_task: asyncio.Task[None] | None = None
        self._player_guide_task: asyncio.Task[None] | None = None
        self._update_task: asyncio.Task[None] | None = None
        self.live_view: LiveView | None = None
        self.guide_view: GuideView | None = None
        self.sports_view: SportsView | None = None
        self.switcher: ChannelSwitcher | None = None
        self.sections: list[ft.Control] = []
        self.section = ft.Container(expand=True)
        self.home: ft.Control | None = None
        self.detail_view: ft.Control | None = None
        self.streams = OneStream()

    async def start(self) -> None:
        creds = await asyncio.to_thread(load_credentials)
        if creds is None:
            self.show_sign_in()
        else:
            await self.show_home(creds)

    def show(self, view: ft.Control) -> None:
        if isinstance(view, PlayerView) and view.mini:
            # The corner player sits over whatever screen is showing and survives changing it.
            self._drop_mini()
            self.page.overlay.append(view)
            self.mini = view
            self.page.update()
            return
        if isinstance(view, PlayerView):
            self._drop_mini()  # a full size stream replaces the small one (OneStream releases it)
        self.page.controls.clear()  # other screens leave the small window where it is
        self.page.add(view)

    def _drop_mini(self) -> None:
        """Take the corner player off the page. The stream itself is released by OneStream."""
        mini, self.mini = self.mini, None
        if mini is not None and mini in self.page.overlay:
            self.page.overlay.remove(mini)
            self.page.update()

    async def minimise_player(self) -> None:
        """Keep the live channel going in a small window while the screen behind is used.

        The channel is opened again in the corner (one connection: the big player is released
        first), so there is a short reconnect.
        """
        channel = self.live_channel
        if channel is None or self.home is None:
            return
        self._stop_switcher()
        self._stop_player_guide()
        await self.streams.close()  # release the big player while it is still on the page
        self.show(self.home)
        await self.play_channel(channel, mini=True)

    async def expand_mini(self) -> None:
        channel = self.live_channel
        if channel is not None:
            await self.play_channel(channel)

    async def close_mini(self) -> None:
        self._stop_player_guide()
        await self.streams.close()
        self._drop_mini()
        await self._resume_downloads()

    def show_sign_in(self) -> None:
        self.show(sign_in_view(self.signed_in))

    async def show_home(self, creds: Credentials) -> None:
        self.client = XtreamClient(creds)
        self.catalogue = await asyncio.to_thread(Catalogue, default_path(creds))
        self.favourites = await asyncio.to_thread(
            favourites.Favourites, favourites.default_path(creds)
        )
        self.recents = await asyncio.to_thread(Recents, favourites.default_path(creds))
        self.progress = await asyncio.to_thread(ProgressStore, progress_path(creds))
        await self._start_downloads(creds)
        self.has_scores_key = await asyncio.to_thread(load_scores_key) is not None
        view = self._build_home()
        self._guide_task = asyncio.create_task(self._start_guide())
        self._update_task = asyncio.create_task(self._check_for_update())
        await view.start()

    async def _start_downloads(self, creds: Credentials) -> None:
        client = self.client
        assert client is not None
        self._downloads_store = await asyncio.to_thread(DownloadStore, downloads_db_path(creds))
        self._downloads_http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=60.0))

        def url_for(item: Download) -> str:
            if item.kind == "movie":
                return client.movie_file_url(item.stream_id, item.ext)
            return client.episode_url(item.stream_id, item.ext)

        self.downloads = DownloadManager(
            self._downloads_store,
            downloads_folder(creds),
            url_for,
            self._downloads_http,
            on_change=self._downloads_changed,
            before_transfer=self._stop_football,
        )
        await self.downloads.resume()  # carry on with what was queued last time

    def _downloads_changed(self) -> None:
        view = self.downloads_view
        if view is not None and self.section.content is view:
            self._refresh_task = asyncio.create_task(view.refresh())

    async def _list_downloads(self) -> list[Download]:
        return await self._downloads_store.all() if self._downloads_store else []

    async def _play_download(self, item: Download) -> None:
        if await self._offline_file(item.key) is None:  # deleted outside the app
            self.page.show_dialog(
                ft.SnackBar(ft.Text("This file is missing. Delete it and download again."))
            )
            return
        await self.play(item.title, "", key=item.key)  # the saved file is found from the key

    async def _remove_download(self, key: str) -> None:
        if self.downloads is not None:
            await self.downloads.remove(key)

    async def _retry_download(self, key: str) -> None:
        if self.downloads is not None:
            await self.downloads.retry(key)

    async def _added_to_downloads(self) -> None:
        self.page.show_dialog(ft.SnackBar(ft.Text("Added to Downloads.")))

    def _football_runner(self) -> FootballRunner:
        """ "Football now". One checker for the session, so test results are remembered."""
        assert self.catalogue is not None and self.client is not None
        client = self.client
        if self._football is None:
            self._football_http = http = httpx.AsyncClient(timeout=httpx.Timeout(10.0))

            def idle() -> bool:
                busy = self.downloads is not None and self.downloads.busy
                return self.streams.current is None and not busy

            checker = LiveChecker(
                lambda url: stream_is_live(http, url),
                idle,
                lambda c: client.live_url(c.stream_id, self.settings.live_format),
            )
            self._football = FootballNow(self.catalogue, lambda: self.guide, checker)
        return self._football.run

    def _build_home(self, selected: int = 0) -> LiveView:
        """The rail and every section, in the theme in use. Rebuilt when the theme changes."""
        assert self.catalogue is not None and self.client is not None
        view = LiveView(
            LiveBrowser(
                self.catalogue,
                self.client,
                favourites=self.favourites,
                recents=self.recents,
                hidden=self._hidden("live"),
                football=self._football_runner(),
            ),
            on_play=self.play_channel,
            on_category_opened=self.category_remembered("live"),
            on_sign_out=self.sign_out,
            start_category=self.settings.last_category.get("live"),
            on_guide_source=self.set_guide_source,
            on_categories_hidden=self.save_settings_now,
        )
        self.live_view = view
        search = SearchView(
            GlobalSearch(self.catalogue, self.client, CatalogueFilter.from_settings(self.settings)),
            on_play=self.play_channel,
            on_open=self.open_title,
        )
        self.downloads_view = DownloadsView(
            self._list_downloads, self._play_download, self._remove_download, self._retry_download
        )
        settings = SettingsView(
            self.settings.theme,
            self.settings.check_updates,
            self.settings.autoplay_next,
            self.change_theme,
            self.set_check_updates,
            self.set_autoplay,
            self.sign_out,
            self.settings.audio_language,
            self.settings.subtitle_language,
            self.set_languages,
            self.settings.hidden_categories,
            self.show_category,
            self.has_scores_key,
            self.set_scores_key,
            self.check_scores,
            self.copy_details,
        )
        guide_view = GuideView(
            GuideGrid(self.guide),
            channels=lambda: list(view.browser.channels),
            on_play=self.play_from_guide,
            on_guide_source=lambda: self.page.show_dialog(view.guide_dialog()),
        )
        self.guide_view = guide_view
        self.sports_view = SportsView(
            SportsService(self.catalogue, lambda: self.guide),
            on_play=self.play_from_guide,
            on_guide_source=lambda: self.page.show_dialog(view.guide_dialog()),
        )
        self.sections = [
            view,
            guide_view,
            self.sports_view,
            self._vod_view("movie"),
            self._vod_view("series"),
            search,
            self.downloads_view,
            settings,
        ]
        self.section = ft.Container(self.sections[selected], expand=True)
        rail = side_rail(self._section_changed)
        rail.selected_index = selected
        self.home = ft.Row([rail, self.section], spacing=0, expand=True)
        self.show(self.home)
        return view

    async def change_theme(self, key: str) -> None:
        """Apply a theme at once. The player is not on screen here, so no stream is touched."""
        if key not in THEMES or key == self.settings.theme or self.client is None:
            return
        if self.streams.current is not None:
            return  # rebuilding would drop a player that still holds the line
        self.settings.theme = key
        try:
            await asyncio.to_thread(save_settings, self.settings)
        except OSError:
            log.warning("Could not save the theme")
        apply_theme(self.page, THEMES[key])
        for section in self.sections:  # the old screens go; their cache handles stay open
            if isinstance(section, VodView | SearchView):
                section.close()
        if self.live_view is not None:
            self.live_view.close()
        if self.sports_view is not None:
            self.sports_view.close()
        view = self._build_home(selected=len(self.sections) - 1)
        self.live_view = view  # its list loads when its section is opened: it is off the page now
        await self._guide_to_screen()

    async def set_autoplay(self, enabled: bool) -> None:
        self.settings.autoplay_next = enabled
        try:
            await asyncio.to_thread(save_settings, self.settings)
        except OSError:
            log.warning("Could not save the autoplay setting")

    async def set_languages(self, audio: str, subtitles: str) -> None:
        if not (is_known(audio) and is_known(subtitles, allow_off=True)):
            return
        self.settings.audio_language = audio
        self.settings.subtitle_language = subtitles
        try:
            await asyncio.to_thread(save_settings, self.settings)
        except OSError:
            log.warning("Could not save the language settings")

    async def set_check_updates(self, enabled: bool) -> None:
        self.settings.check_updates = enabled
        try:
            await asyncio.to_thread(save_settings, self.settings)
        except OSError:
            log.warning("Could not save the update setting")

    async def _check_for_update(self) -> None:
        """Once a day, tell people about a newer release, once per version (ADR 0014)."""
        try:
            release = await check_updates(self.settings, time.time(), __version__)
            await asyncio.to_thread(save_settings, self.settings)
            if release is not None:
                self._announce(release.version, release.url)
        except Exception as exc:  # never in the way of anything else
            log.info("Update check skipped: %s", type(exc).__name__)

    def _announce(self, version: str, url: str) -> None:
        async def open_page(_: ft.Event[ft.SnackBar]) -> None:
            await ft.UrlLauncher().launch_url(url)

        self.page.show_dialog(
            ft.SnackBar(
                ft.Text(f"Version {version} is out."),
                action="See what's new",
                on_action=open_page,
                show_close_icon=True,
                duration=ft.Duration(seconds=15),
            )
        )

    async def _start_guide(self) -> None:
        """Runs as a background task (rule 6): the guide never holds up the app."""
        try:
            store = await asyncio.to_thread(GuideStore)
        except Exception as exc:
            log.warning("Guide unavailable: %s", type(exc).__name__)
            return
        own = self.client.xmltv_url() if self.client is not None else None
        self.guide = Guide(store, await asyncio.to_thread(load_guide_url), default_url=own)
        await self._guide_to_screen()  # what is already stored shows at once
        if await self.guide.refresh_if_stale():
            await self._guide_to_screen()

    async def set_scores_key(self, key: str) -> None:
        try:
            await asyncio.to_thread(save_scores_key, key)
            self.has_scores_key = bool(key.strip())
        except SecretStoreError:
            self.page.show_dialog(ft.SnackBar(ft.Text("The key couldn't be saved.")))

    async def check_scores(self) -> str:
        """Trial run for Settings: what does the free plan really give? Never blocks playback."""
        key = await asyncio.to_thread(load_scores_key)
        if not key:
            return "No key saved yet."
        scores = ScoresClient(key)
        try:
            return (await check_service(scores)).describe()
        finally:
            await scores.aclose()

    async def _guide_to_screen(self) -> None:
        if self.live_view is not None:
            await self.live_view.guide_updated(self.guide)
        if self.guide_view is not None:
            await self.guide_view.guide_updated(self.guide)
        if self.sports_view is not None:
            await self.sports_view.guide_updated(self.guide)

    async def set_guide_source(self, url: str) -> None:
        try:
            await asyncio.to_thread(save_guide_url, url)
        except SecretStoreError:
            self.page.show_dialog(ft.SnackBar(ft.Text("The guide source couldn't be saved.")))
            return
        if self.guide is None:
            return
        self.guide.custom_url = url.strip() or None
        if self._guide_task:
            self._guide_task.cancel()

        async def refresh() -> None:
            assert self.guide is not None
            await self._guide_to_screen()
            if await self.guide.refresh_if_stale(force=True):
                await self._guide_to_screen()

        self._guide_task = asyncio.create_task(refresh())

    def _vod_view(self, kind: VodKind) -> VodView:
        assert self.catalogue is not None and self.client is not None
        browser = VodBrowser(
            self.catalogue,
            self.client,
            kind,
            CatalogueFilter.from_settings(self.settings),
            favourites=self.favourites,
            recents=self.recents,
            progress=self.progress,
            hidden=self._hidden(kind),
        )
        return VodView(
            browser,
            on_open=self.open_title,
            on_category_opened=self.category_remembered(kind),
            start_category=self.settings.last_category.get(kind),
            on_resume=self.resume_title,
            on_categories_hidden=self.save_settings_now,
            home=MoviesHome(browser) if kind == "movie" else None,
            list_downloads=self._list_downloads if kind == "movie" else None,
            play_download=self._play_download if kind == "movie" else None,
            show_downloads=self._show_downloads if kind == "movie" else None,
        )

    def _hidden(self, kind: VodKind | Literal["live"]) -> dict[str, str]:
        """The saved hidden categories of one kind, shared so a change shows at once."""
        return self.settings.hidden_categories.setdefault(kind, {})

    async def save_settings_now(self) -> None:
        await asyncio.to_thread(save_settings, self.settings)

    async def show_category(self, kind: str, category_id: str) -> None:
        """Bring a hidden category back (from Settings)."""
        for saved_kind, hidden in self.settings.hidden_categories.items():
            if saved_kind == kind:
                hidden.pop(category_id, None)
        await self.save_settings_now()

    async def _stop_football(self) -> None:
        if self.live_view is not None:
            await self.live_view.stop_football()

    async def _section_changed(self, e: ft.Event[ft.NavigationRail]) -> None:
        await self._show_section(e.control.selected_index or 0)

    async def _show_downloads(self) -> None:
        """Quick action on the Movies page: go to the Downloads section, rail included."""
        assert self.downloads_view is not None
        index = self.sections.index(self.downloads_view)
        rail = self.home.controls[0]
        if isinstance(rail, ft.NavigationRail):
            rail.selected_index = index
            rail.update()
        await self._show_section(index)

    async def _show_section(self, index: int) -> None:
        await self._stop_football()  # a test stream must not outlast the Live TV screen
        view = self.sections[index]
        self.section.content = view
        self.section.update()
        if isinstance(view, LiveView | VodView | DownloadsView):
            await view.start()
        if isinstance(view, LiveView | VodView):
            await view.refresh_categories()  # hidden or restored since it was last shown
        elif isinstance(view, SettingsView):
            view.show_hidden()
            view.hidden_list.update()
        elif isinstance(view, GuideView | SportsView):
            await view.open()

    def guide_keys_target(self) -> GuideView | None:
        """The Guide view when it is on screen and so should get the arrow keys."""
        shown = bool(self.page.controls) and self.page.controls[0] is self.home
        if shown and self.guide_view is not None and self.section.content is self.guide_view:
            return self.guide_view
        return None

    async def play_from_guide(self, channel: LiveChannel) -> None:
        """Play a channel picked in the Guide. Back returns to the same place in the grid."""
        browser = self.live_view.browser if self.live_view is not None else None
        if browser is not None and browser.category_id != RECENT:
            await browser.record_play(channel)  # in Recent it would reshuffle the grid's rows
        grid = self.guide_view.grid.channels if self.guide_view is not None else []
        await self.play_channel(channel, order=grid)

    def _open_ring(self, channel: LiveChannel, order: list[LiveChannel] | None) -> None:
        """Remember the list this channel came from, for Previous and Next."""
        if order is None:
            browser = self.live_view.browser if self.live_view is not None else None
            order = browser.channels if browser is not None else []
        self._stop_switcher()

        async def switch(next_channel: LiveChannel) -> None:
            if self.switcher is switcher:  # not if the viewer left or opened another list
                await self._switch_channel(next_channel, lambda: self.switcher is switcher)

        switcher = self.switcher = ChannelSwitcher(
            ChannelRing(order, channel.stream_id), switch, self._show_pending, self._revert_pending
        )

    def _stop_switcher(self) -> None:
        if self.switcher is not None:
            self.switcher.cancel()
            self.switcher = None

    def _step_channel(self, delta: int) -> None:
        if self.switcher is not None:
            self.switcher.press(delta)

    def _show_pending(self, channel: LiveChannel) -> None:
        player = self.streams.current
        if isinstance(player, PlayerView):
            player.show_pending(channel.name)

    def _revert_pending(self, channel: LiveChannel) -> None:
        player = self.streams.current
        if isinstance(player, PlayerView):
            player.restore(channel.name)

    async def _switch_channel(
        self, channel: LiveChannel, wanted: Callable[[], bool] | None = None
    ) -> None:
        browser = self.live_view.browser if self.live_view is not None else None
        if browser is not None and browser.category_id != RECENT:
            await browser.record_play(channel)
        await self.play_channel(channel, switching=True, wanted=wanted)

    async def play_channel(
        self,
        channel: LiveChannel,
        retries: int = 0,
        order: list[LiveChannel] | None = None,
        switching: bool = False,
        wanted: Callable[[], bool] | None = None,
        mini: bool = False,
    ) -> None:
        self.live_channel = channel
        self.detail_view = None  # Back returns to the channel list
        if not switching and retries == 0:
            self._open_ring(channel, order)  # opened from a list; a retry or a switch keeps it
        if self.client is not None:

            async def reconnect(attempt: int) -> None:
                # The same channel again; the old stream is released first (one connection).
                await self.play_channel(channel, retries=attempt, mini=mini)

            await self.play(
                channel.name,
                self.client.live_url(channel.stream_id, self.settings.live_format),
                live=True,
                retries=retries,
                on_drop=reconnect,
                on_step=(
                    self._step_channel
                    if not mini and self.switcher and self.switcher.ring.usable
                    else None
                ),
                wanted=wanted,
                mini=mini,
            )
            self._stop_player_guide()
            player = self.streams.current
            if self.guide is not None and self.guide.enabled and isinstance(player, PlayerView):
                # After playback has started, and never waited on (rule 6).
                self._player_guide_task = asyncio.create_task(
                    show_now_next(
                        self.guide,
                        channel.name,
                        lambda: self.streams.current is player,
                        player.show_guide,
                        channel.epg_channel_id,
                    )
                )

    def _stop_player_guide(self) -> None:
        if self._player_guide_task is not None:
            self._player_guide_task.cancel()
            self._player_guide_task = None

    async def resume_title(self, item: Movie | Series) -> None:
        """Open a title from Continue watching and carry on where it stopped."""
        await self.open_title(item, resume=True)

    async def open_title(self, item: Movie | Series, resume: bool = False) -> None:
        if self.client is None:
            return
        view: MovieDetailView | SeriesDetailView
        section = self.section.content
        browser = section.browser if isinstance(section, VodView) else None
        kind: VodKind = "movie" if isinstance(item, Movie) else "series"
        owner = next(
            (s.browser for s in self.sections if isinstance(s, VodView) and s.browser.kind == kind),
            None,
        )

        async def play(
            title: str, url: str, next_up: NextUp | None = None, **progress: Any
        ) -> None:
            if owner is not None:  # also when opened from Search
                await owner.record_watched(item, episode_note(item, title))
            key = progress.get("key")
            if self.progress is not None and isinstance(item, Series) and key:
                await self.progress.link_series(key, item.series_id)  # for Continue watching
            await self.play(title, url, next_up=next_up, **progress)

        if isinstance(item, Movie):
            movie_detail = MovieDetail(self.client, item)

            async def download_movie() -> None:
                if self.downloads is not None:
                    await self.downloads.enqueue(
                        "movie", item.stream_id, movie_detail.extension, item.name
                    )
                    await self._added_to_downloads()

            view = MovieDetailView(
                movie_detail,
                play,
                self.back_to_home,
                self.progress,
                download_movie if self.downloads is not None else None,
            )
        else:
            series_detail = SeriesDetail(self.client, item)

            async def download_episode(episode: Episode) -> None:
                if self.downloads is not None:
                    await self.downloads.enqueue(
                        "episode",
                        episode.id,
                        episode.container_extension,
                        series_detail.episode_title(episode),
                        item.series_id,
                    )
                    await self._added_to_downloads()

            async def download_episodes(episodes: list[Episode]) -> None:
                if self.downloads is None:
                    return
                for episode in episodes:  # saved ones stay; failed or paused ones are queued again
                    await self.downloads.enqueue(
                        "episode",
                        episode.id,
                        episode.container_extension,
                        series_detail.episode_title(episode),
                        item.series_id,
                    )
                count = len(episodes)
                self.page.show_dialog(
                    ft.SnackBar(ft.Text(f"Added {count} episode{'s' if count != 1 else ''}."))
                )

            have = self.downloads is not None
            view = SeriesDetailView(
                series_detail,
                play,
                self.back_to_home,
                self.progress,
                download_episode if have else None,
                download_episodes if have else None,
            )
        if browser is not None and browser.favourites is not None:

            async def star() -> bool:
                return await browser.toggle_favourite(item)

            view.set_star(browser.is_favourite(item), star)
        self.detail_view = view
        self.show(view)
        await view.start()
        if resume:
            await view.resume()

    async def play(
        self,
        title: str,
        url: str,
        live: bool = False,
        key: str | None = None,
        start: float = 0.0,
        next_up: NextUp | None = None,
        retries: int = 0,
        on_drop: Callable[[int], Awaitable[None]] | None = None,
        on_step: Callable[[int], None] | None = None,
        wanted: Callable[[], bool] | None = None,
        mini: bool = False,
    ) -> None:
        """Open a stream. ``wanted`` is asked again just before it opens, under the one-stream
        lock: a channel switch the viewer has since left must not start a stream."""
        self._stop_player_guide()  # a line still on its way belongs to the old stream
        if self.live_view is not None:
            await self.live_view.stop_football()  # its test stream must close first
        if not live:
            self._stop_switcher()  # a channel switch still pending must not replace this
        offline = await self._offline_file(key)
        url = offline or url
        if self.downloads is not None and offline is None:
            await self.downloads.pause()  # the line allows one stream: playback gets it

        async def open_player() -> PlayerView:
            # Runs only after the previous stream has been released.
            if wanted is not None and not wanted():
                raise SwitchDropped
            player = PlayerView(
                title,
                url,
                on_back=self.close_mini if mini else self.back_from_player,
                live=live,
                progress=self.progress if key else None,
                key=key,
                start_at=start,
                next_up=next_up,
                autoplay_next=self.settings.autoplay_next,
                on_drop=on_drop if live else None,
                retries=retries,
                on_step=on_step if live else None,
                on_minimise=self.minimise_player if live and not mini else None,
                mini=mini,
                on_expand=self.expand_mini if mini else None,
                mpv_options=(
                    dict(LIVE_MPV_OPTIONS)
                    if live
                    else mpv_language_options(
                        self.settings.audio_language, self.settings.subtitle_language
                    )
                ),
            )
            self.show(player)
            return player

        try:
            if wanted is not None and not wanted():
                return
            await self.streams.open(open_player)
        except SwitchDropped:
            return
        except Exception:
            log.warning("Could not start the player")
            await self.back_from_player()
            self.page.show_dialog(ft.SnackBar(ft.Text("The player couldn't start.")))

    async def _offline_file(self, key: str | None) -> str | None:
        """The downloaded copy of a film or episode, if there is one."""
        if self.downloads is None or not key:
            return None
        kind, _, number = key.partition(":")
        if kind not in ("movie", "episode") or not number.isdigit():
            return None
        path = await self.downloads.offline_path(kind, int(number))
        return str(path) if path else None

    async def _resume_downloads(self) -> None:
        if self.downloads is not None:
            await self.downloads.resume()

    async def copy_details(self) -> None:
        """Put the version, system and recent warnings (redacted) on the clipboard."""
        try:
            if self._clipboard is None:
                self._clipboard = ft.Clipboard()
                self.page.services.append(self._clipboard)
            await self._clipboard.set(report(list(RECENT_LOG.lines)))
            self.page.show_dialog(ft.SnackBar(ft.Text("Copied. You can paste it into a message.")))
        except Exception as exc:  # copying is a convenience, never a crash
            log.warning("Copy details failed: %s", type(exc).__name__)

    async def back_from_player(self) -> None:
        """Back to the movie or series page the stream came from, else the home view."""
        self._stop_player_guide()
        self._stop_switcher()
        await self.streams.close()  # the player saves where it stopped as it is released
        self._drop_mini()
        await self._resume_downloads()
        if self.detail_view is not None:
            refresh = getattr(self.detail_view, "refresh_progress", None)
            if refresh is not None:
                await refresh()
            self.show(self.detail_view)
        elif self.home is not None:
            self.show(self.home)

    async def back_to_home(self) -> None:
        self._stop_switcher()
        self.detail_view = None
        if self.mini is None:  # a small window keeps its stream (and the downloads paused)
            await self.streams.close()
            await self._resume_downloads()
        if self.home is not None:
            self.show(self.home)
        if isinstance(self.section.content, VodView):
            await self.section.content.favourites_changed()

    def category_remembered(
        self, kind: VodKind | Literal["live"]
    ) -> Callable[[str], Awaitable[None]]:
        async def remember(category_id: str) -> None:
            self.settings.last_category[kind] = category_id
            await asyncio.to_thread(save_settings, self.settings)

        return remember

    async def close_account(self) -> None:
        self._stop_switcher()
        self._stop_player_guide()
        if self._update_task is not None:
            self._update_task.cancel()
            self._update_task = None
        await self.streams.close()
        self._drop_mini()
        if self.downloads is not None:
            await self.downloads.pause()
            self.downloads = None
        if self._downloads_http is not None:
            await self._downloads_http.aclose()
            self._downloads_http = None
        if self.live_view is not None:
            await self.live_view.stop_football()
        if self._football_http is not None:
            await self._football_http.aclose()
        self._football = self._football_http = None
        if self._downloads_store is not None:
            self._downloads_store.close()
            self._downloads_store = None
        self.downloads_view = None
        for section in self.sections:
            if isinstance(section, VodView | SearchView):
                section.close()
        self.live_view = self.guide_view = self.home = self.detail_view = None
        self.sections = []
        if self.client:
            await self.client.aclose()
        if self.catalogue:
            self.catalogue.close()
        if self.favourites:
            self.favourites.close()
        if self.recents:
            self.recents.close()
        if self.progress:
            self.progress.close()
            self.progress = None
        if self._guide_task:
            self._guide_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._guide_task
        if self.guide:
            self.guide.store.close()
        self.guide = self._guide_task = None
        self.client = self.catalogue = self.favourites = self.recents = None

    async def signed_in(self, creds: Credentials) -> None:
        try:
            await asyncio.to_thread(save_credentials, creds)
        except SecretStoreError:
            # Still let them in for this session; they'll be asked again next launch.
            log.warning("Could not save the account in the keychain")
            self.page.show_dialog(
                ft.SnackBar(ft.Text("Signed in, but the account couldn't be remembered."))
            )
        await self.show_home(creds)

    async def sign_out(self) -> None:
        try:
            await asyncio.to_thread(clear_credentials)
        except SecretStoreError:
            log.warning("Could not remove the account from the keychain")
        await self.close_account()
        self.show_sign_in()


async def main(page: ft.Page) -> None:
    if RECENT_LOG not in logging.getLogger().handlers:
        logging.getLogger().addHandler(RECENT_LOG)  # for "Copy details" in Settings
    page.title = "Open IPTV Player"
    page.padding = 0  # the side rail reaches the window's edges
    app = App(page)
    apply_theme(page, find_theme(app.settings.theme))

    async def on_close(_: ft.Event[ft.Page]) -> None:
        # Free the line's only connection even if the process lingers after the window.
        await app.close_account()

    async def on_key(e: ft.KeyboardEvent) -> None:
        # The player has no text fields, so keys only matter while it is showing.
        player = app.streams.current
        if isinstance(player, PlayerView):
            await player.handle_key(e.key, e.ctrl, e.alt, e.meta)
        elif (guide := app.guide_keys_target()) is not None and not (e.ctrl or e.alt or e.meta):
            await guide.handle_key(e.key)

    page.on_keyboard_event = on_key
    page.on_close = on_close
    page.on_disconnect = on_close
    await app.start()


def run() -> None:
    ft.run(main)


if __name__ == "__main__":
    run()
