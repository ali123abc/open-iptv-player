"""Entry point for packaged builds.

`flet build` needs a module file at the root of the app folder (`src/`), so this file
starts the app that lives in the `iptv_app` package. If the app fails while starting
(for example a missing library on a TV stick, where there is no console), the error is
shown on screen so it can be photographed.
"""

import os
import sys
import traceback

import flet as ft

if hasattr(sys, "getandroidapilevel") and os.environ.get("FLET_APP_STORAGE_DATA"):
    # platformdirs finds the app's private folder on Android by looking for it in
    # sys.path; make sure Flet's storage folder (inside it) is there.
    sys.path.append(os.environ["FLET_APP_STORAGE_DATA"])


def _error_text() -> str:
    """The current exception as text, with URL credentials masked."""
    text = traceback.format_exc()
    try:
        from iptv_core.redact import redact

        return redact(text)
    except Exception:  # redact itself unavailable: show the error without it
        return text


def _show_error(page: ft.Page, text: str) -> None:
    page.controls.clear()
    page.scroll = ft.ScrollMode.AUTO
    page.add(
        ft.Text("Open IPTV Player could not start", size=24, weight=ft.FontWeight.BOLD),
        ft.Text("Please photograph this screen.", size=16),
        ft.Text(text[-2500:], size=13, selectable=True, font_family="monospace"),
    )
    page.update()


def run() -> None:
    try:
        from iptv_app.main import main
    except Exception:
        text = _error_text()

        async def failed(page: ft.Page) -> None:
            _show_error(page, text)

        ft.run(failed)
        return

    async def guarded(page: ft.Page) -> None:
        try:
            await main(page)
        except Exception:
            _show_error(page, _error_text())

    ft.run(guarded)


if __name__ == "__main__":
    run()
