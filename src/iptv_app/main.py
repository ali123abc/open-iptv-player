"""App entry point. Milestone 0 shell: a sign-in screen that verifies the account.

Real screens (browse, player, guide) arrive in milestones 2 to 4.
"""

from __future__ import annotations

import flet as ft

from iptv_core import AuthError, Credentials, XtreamClient, XtreamError


async def main(page: ft.Page) -> None:
    page.title = "Open IPTV Player"
    page.theme_mode = ft.ThemeMode.DARK

    server = ft.TextField(label="Server URL", hint_text="http://example.com:8080", width=400)
    username = ft.TextField(label="Username", width=400)
    password = ft.TextField(label="Password", password=True, can_reveal_password=True, width=400)
    status = ft.Text()

    async def sign_in(_: ft.Event[ft.Button]) -> None:
        status.value = "Checking…"
        page.update()
        creds = Credentials(server.value or "", username.value or "", password.value or "")
        try:
            async with XtreamClient(creds) as client:
                info = await client.account_info()
            status.value = f"Signed in. Account status: {info.user_info.status or 'unknown'}"
        except AuthError:
            status.value = "Username or password not accepted."
        except XtreamError as exc:
            status.value = str(exc)
        page.update()

    page.add(
        ft.Column(
            [
                ft.Text("Open IPTV Player", size=28, weight=ft.FontWeight.BOLD),
                server,
                username,
                password,
                ft.Button("Sign in", on_click=sign_in),
                status,
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
    )


def run() -> None:
    ft.run(main)


if __name__ == "__main__":
    run()
