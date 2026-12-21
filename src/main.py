"""Entry point for packaged builds.

`flet build` needs a module file at the root of the app folder (`src/`), so this file
starts the app that lives in the `iptv_app` package.
"""

from iptv_app.main import run

if __name__ == "__main__":
    run()
