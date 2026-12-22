"""The E2E setup may only name localhost or the made-up provider host."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED = {"127.0.0.1", "localhost", "xtream.example.invalid", "img.example.invalid"}
# Flutter's renderer and fonts: fetched from Google by the web page. Nothing else.
ALLOWED_PREFIXES = ("https://www.gstatic.com/flutter-canvaskit/", "https://fonts.gstatic.com/")
URL = re.compile(r"""https?://[^\s"'<>)\\]+""")
ROOT = Path(__file__).resolve().parent.parent


def test_e2e_files_only_point_at_allowed_hosts() -> None:
    files = [
        p
        for base in (ROOT / "e2e", ROOT / "fixtures" / "fake_xtream")
        for p in base.rglob("*")
        if p.suffix in {".py", ".json", ".md"} and p.name != "test_hosts.py"
    ]
    assert files
    bad = []
    for path in files:
        for url in URL.findall(path.read_text(encoding="utf-8")):
            if url.startswith(ALLOWED_PREFIXES) or "{" in url:
                continue
            host = urlsplit(url).hostname
            if host not in ALLOWED:
                bad.append(f"{path.name}: {url}")
    assert not bad, bad
