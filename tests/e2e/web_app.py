"""Start the app as a web page for the journey tests.

Usage: ``python web_app.py <port> <data-dir>``. The keychain is replaced by a memory-only
store and every data folder points into ``<data-dir>``, so a test run never reads or
writes the real account, cache or settings.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main(port: int, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    for var in ("HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "APPDATA"):
        os.environ[var] = str(data_dir)
    os.environ["FLET_FORCE_WEB_SERVER"] = "true"

    import keyring
    from keyring.backend import KeyringBackend

    class MemoryKeyring(KeyringBackend):
        priority = 1  # type: ignore[assignment]
        _items: dict[tuple[str, str], str] = {}  # noqa: RUF012

        def get_password(self, service: str, username: str) -> str | None:
            return self._items.get((service, username))

        def set_password(self, service: str, username: str, password: str) -> None:
            self._items[(service, username)] = password

        def delete_password(self, service: str, username: str) -> None:
            self._items.pop((service, username), None)

    keyring.set_keyring(MemoryKeyring())

    import flet as ft

    from iptv_app.main import main as app_main

    ft.run(app_main, view=ft.AppView.WEB_BROWSER, host="127.0.0.1", port=port, assets_dir=None)


if __name__ == "__main__":
    main(int(sys.argv[1]), Path(sys.argv[2]))
