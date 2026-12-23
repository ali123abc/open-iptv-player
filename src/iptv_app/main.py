"""App entry point: Live TV, Movies and Series for the saved account, or sign-in."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

import flet as ft

from iptv_app.detail import MovieDetail, SeriesDetail
from iptv_app.global_search import GlobalSearch
from iptv_app.guide_service import Guide, show_now_next
from iptv_app.live_browser import LiveBrowser
from iptv_app.playback import NextUp, OneStream
from iptv_app.theme import THEMES, apply_theme, find_theme
from iptv_app.views.detail import MovieDetailView, SeriesDetailView
from iptv_app.views.live import LiveView
from iptv_app.views.parts import side_rail
from iptv_app.views.player import PlayerView
from iptv_app.views.search import SearchView
from iptv_app.views.settings import SettingsView
from iptv_app.views.sign_in import sign_in_view
from iptv_app.views.vod import VodView
from iptv_app.vod_browser import VodBrowser, VodKind
from iptv_core import Credentials, XtreamClient, favourites
from iptv_core.cache import Catalogue, default_path
from iptv_core.filters import CatalogueFilter
from iptv_core.guide import GuideStore
from iptv_core.languages import is_known, mpv_language_options
from iptv_core.models import LiveChannel, Movie, Series
from iptv_core.progress import ProgressStore
from iptv_core.progress import default_path as progress_path
from iptv_core.recents import Recents
from iptv_core.secrets import (
    SecretStoreError,
    clear_credentials,
    load_credentials,
    load_guide_url,
    save_credentials,
    save_guide_url,
)
from iptv_core.settings import Settings, load_settings, save_settings
from iptv_core.updates import check as check_updates
from iptv_core.version import __version__

log = logging.getLogger(__name__)


def episode_note(item: Movie | Series, title: str) -> str | None:
    """The episode part of a player title (``"Series: 3. Name"``), for Recently watched."""
    if isinstance(item, Series) and ": " in title:
        return title.split(": ", 1)[1]
    return None


class App:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.settings: Settings = load_settings()
        self.client: XtreamClient | None = None
        self.catalogue: Catalogue | None = None
        self.favourites: favourites.Favourites | None = None
        self.recents: Recents | None = None
        self.guide: Guide | None = None
        self.progress: ProgressStore | None = None
        self._guide_task: asyncio.Task[None] | None = None
        self._player_guide_task: asyncio.Task[None] | None = None
        self._update_task: asyncio.Task[None] | None = None
        self.live_view: LiveView | None = None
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
        self.page.controls.clear()
        self.page.add(view)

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
        view = self._build_home()
        self._guide_task = asyncio.create_task(self._start_guide())
        self._update_task = asyncio.create_task(self._check_for_update())
        await view.start()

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
        )
        self.sections = [view, self._vod_view("movie"), self._vod_view("series"), search, settings]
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
        self.guide = Guide(store, await asyncio.to_thread(load_guide_url))
        await self._guide_to_screen()  # what is already stored shows at once
        if await self.guide.refresh_if_stale():
            await self._guide_to_screen()

    async def _guide_to_screen(self) -> None:
        if self.live_view is not None:
            await self.live_view.guide_updated(self.guide)

    async def set_guide_source(self, url: str) -> None:
        try:
            await asyncio.to_thread(save_guide_url, url)
        except SecretStoreError:
            self.page.show_dialog(ft.SnackBar(ft.Text("The guide source couldn't be saved.")))
            return
        if self.guide is None:
            return
        self.guide.url = url.strip() or None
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

    async def _section_changed(self, e: ft.Event[ft.NavigationRail]) -> None:
        index = e.control.selected_index or 0
        view = self.sections[index]
        self.section.content = view
        self.section.update()
        if isinstance(view, LiveView | VodView):
            await view.start()
            await view.refresh_categories()  # hidden or restored since it was last shown
        elif isinstance(view, SettingsView):
            view.show_hidden()
            view.hidden_list.update()

    async def play_channel(self, channel: LiveChannel) -> None:
        self.detail_view = None  # Back returns to the channel list
        if self.client is not None:
            await self.play(
                channel.name,
                self.client.live_url(channel.stream_id, self.settings.live_format),
                live=True,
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
            view = MovieDetailView(
                MovieDetail(self.client, item), play, self.back_to_home, self.progress
            )
        else:
            view = SeriesDetailView(
                SeriesDetail(self.client, item), play, self.back_to_home, self.progress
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
    ) -> None:
        self._stop_player_guide()  # a line still on its way belongs to the old stream

        async def open_player() -> PlayerView:
            # Runs only after the previous stream has been released.
            player = PlayerView(
                title,
                url,
                on_back=self.back_from_player,
                live=live,
                progress=self.progress if key else None,
                key=key,
                start_at=start,
                next_up=next_up,
                autoplay_next=self.settings.autoplay_next,
                mpv_options=(
                    {}
                    if live
                    else mpv_language_options(
                        self.settings.audio_language, self.settings.subtitle_language
                    )
                ),
            )
            self.show(player)
            return player

        try:
            await self.streams.open(open_player)
        except Exception:
            log.warning("Could not start the player")
            await self.back_from_player()
            self.page.show_dialog(ft.SnackBar(ft.Text("The player couldn't start.")))

    async def back_from_player(self) -> None:
        """Back to the movie or series page the stream came from, else the home view."""
        self._stop_player_guide()
        await self.streams.close()  # the player saves where it stopped as it is released
        if self.detail_view is not None:
            refresh = getattr(self.detail_view, "refresh_progress", None)
            if refresh is not None:
                await refresh()
            self.show(self.detail_view)
        elif self.home is not None:
            self.show(self.home)

    async def back_to_home(self) -> None:
        self.detail_view = None
        await self.streams.close()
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
        self._stop_player_guide()
        if self._update_task is not None:
            self._update_task.cancel()
            self._update_task = None
        await self.streams.close()
        for section in self.sections:
            if isinstance(section, VodView | SearchView):
                section.close()
        self.live_view = self.home = self.detail_view = None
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

    page.on_keyboard_event = on_key
    page.on_close = on_close
    page.on_disconnect = on_close
    await app.start()


def run() -> None:
    ft.run(main)


if __name__ == "__main__":
    run()
