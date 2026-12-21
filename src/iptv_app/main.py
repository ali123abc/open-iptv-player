"""App entry point: opens the saved account, or the sign-in screen when there is none."""

from __future__ import annotations

import asyncio
import logging

import flet as ft

from iptv_app.views.home import home_view
from iptv_app.views.sign_in import sign_in_view
from iptv_core import Credentials
from iptv_core.secrets import (
    SecretStoreError,
    clear_credentials,
    load_credentials,
    save_credentials,
)

log = logging.getLogger(__name__)


class App:
    def __init__(self, page: ft.Page) -> None:
        self.page = page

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
        self.show(home_view(creds, self.sign_out))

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
        self.show_sign_in()


async def main(page: ft.Page) -> None:
    page.title = "Open IPTV Player"
    page.theme_mode = ft.ThemeMode.DARK
    await App(page).start()


def run() -> None:
    ft.run(main)


if __name__ == "__main__":
    run()
