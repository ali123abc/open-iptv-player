"""Sign-in screen."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any, cast

import flet as ft

from iptv_app.account import check_account, is_plain_http, normalise_server_url
from iptv_app.theme import metrics
from iptv_core import Credentials

HTTP_WARNING = (
    "This server uses plain http, so your password is sent unencrypted. "
    "Most IPTV providers only offer http; use https if yours supports it."
)

FORM_WIDTH = 440
NOTICE_SECONDS = 2.5  # how long a sign-in warning stays up before the app opens


class SignInView(ft.Container):
    """The sign-in screen. It moves focus with the arrow keys, because a TV remote has no mouse
    and a focused text box keeps the arrows for itself."""

    def __init__(self, content: ft.Control, order: list[ft.Control]) -> None:
        super().__init__(
            content, alignment=ft.Alignment.CENTER, padding=metrics().margin, expand=True
        )
        self.order = order
        self.current = 0

    def focused(self, control: ft.Control) -> Callable[[ft.Event[Any]], None]:
        def handler(_: ft.Event[Any]) -> None:
            self.current = self.order.index(control)

        return handler

    async def handle_key(self, key: str) -> bool:
        """Up and Down move between the boxes and the button. False for any other key."""
        step = {"ARROW DOWN": 1, "ARROW UP": -1}.get(key.upper())
        if step is None:
            return False
        self.current = min(max(self.current + step, 0), len(self.order) - 1)
        with contextlib.suppress(RuntimeError):  # not on screen
            await cast(Any, self.order[self.current]).focus()
        return True


def sign_in_view(on_signed_in: Callable[[Credentials], Awaitable[None]]) -> SignInView:
    def field(label: str, **options: Any) -> ft.TextField:
        return ft.TextField(
            label=label,
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border_radius=metrics().radius,
            border_color=ft.Colors.TRANSPARENT,
            focused_border_color=ft.Colors.PRIMARY,
            focused_border_width=3,  # clear on a TV, seen from the sofa
            **options,
        )

    server = field(
        "Server URL",
        hint_text="http://host:8080",
        autofocus=True,
        text_input_action=ft.TextInputAction.NEXT,
    )
    username = field("Username", autocorrect=False, text_input_action=ft.TextInputAction.NEXT)
    password = field(
        "Password",
        password=True,
        can_reveal_password=True,
        text_input_action=ft.TextInputAction.DONE,
    )
    warning = ft.Text(
        HTTP_WARNING,
        color=ft.Colors.TERTIARY,
        theme_style=ft.TextThemeStyle.BODY_SMALL,
        visible=False,
    )
    status = ft.Text(visible=False)
    button = ft.FilledButton("Sign in", height=48)

    def on_server_change(_: ft.Event[ft.TextField]) -> None:
        warning.visible = is_plain_http(normalise_server_url(server.value or ""))
        warning.update()

    async def sign_in(_: ft.Event[Any]) -> None:
        if button.disabled:
            return  # already checking: don't sign in twice
        creds = Credentials(
            normalise_server_url(server.value or ""),
            (username.value or "").strip(),
            password.value or "",
        )
        button.disabled = True
        status.value = "Checking your account…"
        status.color = ft.Colors.ON_SURFACE_VARIANT
        status.visible = True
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
        if result.notice:
            status.value = result.notice
            status.color = ft.Colors.ON_SURFACE_VARIANT
            status.update()
            await asyncio.sleep(NOTICE_SECONDS)
        await on_signed_in(creds)

    def go_to(next_field: ft.TextField) -> Callable[[ft.Event[ft.TextField]], Awaitable[None]]:
        """The keyboard's Next key (a TV remote has no Tab) moves on to the next field."""

        async def handler(_: ft.Event[ft.TextField]) -> None:
            with contextlib.suppress(RuntimeError):  # not on screen
                await next_field.focus()

        return handler

    server.on_submit = go_to(username)
    username.on_submit = go_to(password)
    server.on_change = on_server_change
    server.on_blur = on_server_change
    password.on_submit = sign_in  # type: ignore[assignment]
    button.on_click = sign_in

    form = ft.Column(
        [
            ft.Text("Open IPTV Player", theme_style=ft.TextThemeStyle.HEADLINE_LARGE),
            ft.Text("Sign in with your Xtream Codes account.", color=ft.Colors.ON_SURFACE_VARIANT),
            server,
            warning,
            username,
            password,
            button,
            status,
        ],
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        spacing=metrics().gap,
        tight=True,
    )
    card = ft.Container(
        form,
        width=FORM_WIDTH,
        padding=metrics().margin + metrics().gap_small,
        bgcolor=ft.Colors.SURFACE_CONTAINER,
        border_radius=metrics().radius * 2,
    )
    page = ft.Column(
        [card],
        alignment=ft.MainAxisAlignment.CENTER,
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        scroll=ft.ScrollMode.AUTO,  # for windows too short for the form
        expand=True,
    )
    view = SignInView(page, [server, username, password, button])
    for control in view.order:
        cast(Any, control).on_focus = view.focused(control)
    return view
