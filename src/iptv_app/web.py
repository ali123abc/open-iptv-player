"""Trial: serve the app as a web page so an iPad on the home network can open it.

Run with ``python -m iptv_app.web``. The page is open to anyone on the same network,
and the saved login lives on this PC, so a passcode (``OIP_PASSCODE``) is required.
"""

from __future__ import annotations

import hmac
import os
import socket

import flet as ft

from iptv_app import main as app_main

PORT = 8550


def passcode_ok(typed: str, expected: str) -> bool:
    """Constant-time check; an empty expected passcode never matches."""
    return bool(expected) and hmac.compare_digest(typed.encode(), expected.encode())


def lan_address() -> str:
    """This PC's address on the home network (no traffic is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return str(s.getsockname()[0])
        except OSError:
            return "127.0.0.1"


async def gated_main(page: ft.Page) -> None:
    expected = os.environ.get("OIP_PASSCODE", "")
    page.title = "Open IPTV Player"
    box = ft.TextField(label="Passcode", password=True, autofocus=True, width=280)
    note = ft.Text("")

    async def submit(_: ft.Event[ft.Control]) -> None:
        if passcode_ok(box.value or "", expected):
            page.controls.clear()
            await app_main.main(page, live_format="m3u8")
        else:
            note.value = "Wrong passcode"
            page.update()

    box.on_submit = submit
    page.add(
        ft.Column(
            [ft.Text("Open IPTV Player", size=22), box, ft.Button("Open", on_click=submit), note],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
    )


def run() -> None:
    if not os.environ.get("OIP_PASSCODE"):
        raise SystemExit("Set OIP_PASSCODE first: the page is open to your whole network.")
    print(f"Open this on the iPad (same Wi-Fi): http://{lan_address()}:{PORT}")
    ft.run(gated_main, view=ft.AppView.WEB_BROWSER, host="0.0.0.0", port=PORT, no_cdn=True)  # noqa: S104


if __name__ == "__main__":
    run()
