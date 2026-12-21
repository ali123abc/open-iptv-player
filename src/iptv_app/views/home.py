"""Home view placeholder until the live TV browser arrives."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from iptv_core import Credentials


def home_view(creds: Credentials, on_sign_out: Callable[[], Awaitable[None]]) -> ft.Control:
    async def sign_out(_: ft.Event[ft.OutlinedButton]) -> None:
        await on_sign_out()

    column = ft.Column(
        [
            ft.Text("Signed in", size=24, weight=ft.FontWeight.BOLD),
            ft.Text("Live TV browsing arrives in the next update."),
            ft.OutlinedButton("Sign out", on_click=sign_out),
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        alignment=ft.MainAxisAlignment.CENTER,
        tight=True,
    )
    return ft.Container(column, alignment=ft.Alignment.CENTER, expand=True)
