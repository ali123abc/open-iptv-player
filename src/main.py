"""Entry point for packaged builds.

`flet build` needs a module file at the root of the app folder (`src/`), so this file
starts the app that lives in the `iptv_app` package.
"""

import os
import sys

if hasattr(sys, "getandroidapilevel") and os.environ.get("FLET_APP_STORAGE_DATA"):
    # platformdirs finds the app's private folder on Android by looking for it in
    # sys.path; make sure Flet's storage folder (inside it) is there.
    sys.path.append(os.environ["FLET_APP_STORAGE_DATA"])

from iptv_app.main import run

if __name__ == "__main__":
    run()
