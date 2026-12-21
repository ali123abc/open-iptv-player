"""App entry point: opens Live TV for the saved account, or the sign-in screen."""

from __future__ import annotations

import asyncio
import logging

import flet as ft

from iptv_app.live_browser import LiveBrowser
from iptv_app.views.live import LiveView
from iptv_app.views.sign_in import sign_in_view
from iptv_core import Credentials, XtreamClient
from iptv_core.cache import Catalogue, default_path
from iptv_core.models import LiveChannel
from iptv_core.secrets import (
    SecretStoreError,
    clear_credentials,
    load_credentials,
    save_credentials,
)
from iptv_core.settings import Settings, load_settings, save_settings

log = logging.getLogger(__name__)


class App:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.settings: Settings = load_settings()
        self.client: XtreamClient | None = None
        self.catalogue: Catalogue | None = None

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
        view = LiveView(
            LiveBrowser(self.catalogue, self.client),
            on_play=self.play,
            on_category_opened=self.remember_category,
            on_sign_out=self.sign_out,
            start_category=self.settings.last_category.get("live"),
        )
        self.show(view)
        await view.start()

    async def play(self, channel: LiveChannel) -> None:
        self.page.show_dialog(ft.SnackBar(ft.Text(f"Playing {channel.name} arrives next.")))

    async def remember_category(self, category_id: str) -> None:
        self.settings.last_category["live"] = category_id
        await asyncio.to_thread(save_settings, self.settings)

    async def close_account(self) -> None:
        if self.client:
            await self.client.aclose()
        if self.catalogue:
            self.catalogue.close()
        self.client = self.catalogue = None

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
    page.theme_mode = ft.ThemeMode.DARK
    await App(page).start()


def run() -> None:
    ft.run(main)


if __name__ == "__main__":
    run()
