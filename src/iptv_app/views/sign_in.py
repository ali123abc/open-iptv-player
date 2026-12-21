"""Sign-in screen."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from iptv_app.account import check_account, is_plain_http, normalise_server_url
from iptv_core import Credentials

HTTP_WARNING = (
    "This server uses plain http, so your password is sent unencrypted. "
    "Most IPTV providers only offer http; use https if yours supports it."
)


def sign_in_view(on_signed_in: Callable[[Credentials], Awaitable[None]]) -> ft.Control:
    server = ft.TextField(label="Server URL", hint_text="http://host:8080", width=400)
    username = ft.TextField(label="Username", width=400, autocorrect=False)
    password = ft.TextField(label="Password", password=True, can_reveal_password=True, width=400)
    warning = ft.Text(
        HTTP_WARNING,
        color=ft.Colors.TERTIARY,
        width=400,
        theme_style=ft.TextThemeStyle.BODY_SMALL,
        visible=False,
    )
    status = ft.Text(width=400)
    button = ft.Button("Sign in")

    def on_server_change(_: ft.Event[ft.TextField]) -> None:
        warning.visible = is_plain_http(normalise_server_url(server.value or ""))
        warning.update()

    async def sign_in(_: ft.Event[ft.Button]) -> None:
        creds = Credentials(
            normalise_server_url(server.value or ""),
            (username.value or "").strip(),
            password.value or "",
        )
        button.disabled = True
        status.value = "Checking your account…"
        status.color = None
        status.update()
        button.update()
        result = await check_account(creds)
        button.disabled = False
        button.update()
        if result.error:
            status.value = result.error
            status.color = ft.Colors.ERROR
            status.update()
            return
        await on_signed_in(creds)

    server.on_change = on_server_change
    server.on_blur = on_server_change
    password.on_submit = sign_in  # type: ignore[assignment]
    button.on_click = sign_in

    column = ft.Column(
        [
            ft.Text("Open IPTV Player", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
            ft.Text("Sign in with your Xtream Codes account."),
            server,
            warning,
            username,
            password,
            button,
            status,
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        alignment=ft.MainAxisAlignment.CENTER,
        tight=True,
    )
    return ft.Container(column, alignment=ft.Alignment.CENTER, expand=True)
