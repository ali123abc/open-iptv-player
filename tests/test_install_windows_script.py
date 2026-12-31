"""scripts/install-windows.ps1 against a fake release list and fake files (needs pwsh)."""

from __future__ import annotations

import functools
import http.server
import io
import json
import shutil
import subprocess
import threading
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "install-windows.ps1"
PWSH = shutil.which("pwsh")
EXE = "open-iptv-player.exe"

needs_pwsh = pytest.mark.skipif(PWSH is None, reason="needs PowerShell (pwsh)")


def test_never_changes_system_wide_protection() -> None:
    text = SCRIPT.read_text()
    for forbidden in (
        "Set-ExecutionPolicy",
        "Set-MpPreference",
        "Add-MpPreference",
        "SmartScreen",
        "RunAs",
        "-Verb",
        "HKLM",
    ):
        assert forbidden not in text.replace("SmartScreen, Defender or the execution", "")
    assert "Unblock-File -LiteralPath $path }" in text  # one file at a time


def _release(tag: str, assets: list[str], base: str, prerelease: bool = False) -> dict:
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": prerelease,
        "assets": [{"name": a, "browser_download_url": f"{base}/files/{tag}/{a}"} for a in assets],
    }


def _app_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(EXE, "MZ fake app")
        z.writestr("Licences/LICENSE", "licence")
    return buf.getvalue()


def _wrapped_setup() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Open-IPTV-Player-9.9.9-windows-setup.exe", b"MZ fake setup")
        z.writestr("open-iptv-player-windows.zip", _app_zip())
    return buf.getvalue()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    root = tmp_path / "web"
    root.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a, **k: None  # type: ignore[attr-defined]  # quiet the server
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", root
    httpd.shutdown()


def _run(
    tmp_path: Path, releases_url: str | None, *args: str
) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
    install, downloads, trash = tmp_path / "app", tmp_path / "dl", tmp_path / "trash"
    downloads.mkdir(exist_ok=True)
    (tmp_path / "home").mkdir(exist_ok=True)
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "HOME": str(tmp_path / "home"),
        "IPTV_INSTALL_DIR": str(install),
        "IPTV_DOWNLOADS_DIR": str(downloads),
        "IPTV_TRASH_DIR": str(trash),
        "IPTV_NO_OPEN": "1",
        "IPTV_SKIP_SETUP": "1",
        "TMPDIR": str(tmp_path),
    }
    if releases_url:
        env["IPTV_RELEASES_URL"] = releases_url
    done = subprocess.run(  # noqa: S603  # our own script, fixed arguments
        [PWSH or "pwsh", "-NoProfile", "-File", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done, install, downloads, trash


@needs_pwsh
def test_picks_the_newest_release_with_a_windows_file_and_tidies_up(
    tmp_path: Path, server: tuple[str, Path]
) -> None:
    base, root = server
    releases = [
        _release("v2.0.0-rc", ["Open-IPTV-Player-2.0.0-windows-setup.exe"], base, prerelease=True),
        _release("v1.1.0", ["Open-IPTV-Player-1.1.0-windows-setup.exe"], base),
        _release("v1.0.0", ["Open-IPTV-Player-1.0.0-windows-setup.exe"], base),
    ]
    (root / "releases.json").write_text(json.dumps(releases, indent=2))
    path = root / "files" / "v1.1.0"
    path.mkdir(parents=True)
    (path / "Open-IPTV-Player-1.1.0-windows-setup.exe").write_bytes(b"MZ fake setup")
    downloads = tmp_path / "dl"
    downloads.mkdir()
    (downloads / "Open-IPTV-Player-0.3.0-windows-setup.exe").write_text("old")
    (downloads / "open-iptv-player-windows (1).zip").write_text("old")
    (downloads / "notes.zip").write_text("not ours")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / EXE).write_text("installed")  # stands in for the setup's result
    done, _, downloads, trash = _run(tmp_path, f"{base}/releases.json")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "v1.1.0" in done.stdout and "v2.0.0-rc" not in done.stdout
    assert (downloads / "notes.zip").exists()
    assert len(list(trash.iterdir())) == 2
    assert not list(downloads.glob("Open-IPTV-Player-*"))


@needs_pwsh
def test_takes_a_wrapped_test_build_and_never_trashes_the_given_file(tmp_path: Path) -> None:
    downloads = tmp_path / "dl"
    downloads.mkdir()
    given = downloads / "open-iptv-player-windows-1.zip"
    given.write_bytes(_wrapped_setup())
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / EXE).write_text("installed")
    done, _, _, trash = _run(tmp_path, None, "-File", str(given))
    assert done.returncode == 0, done.stdout + done.stderr
    assert given.exists() and not trash.exists()


@needs_pwsh
def test_an_unzipped_app_replaces_the_old_one_and_the_old_one_goes_to_the_bin(
    tmp_path: Path,
) -> None:
    given = tmp_path / "app.zip"
    given.write_bytes(_app_zip())
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / EXE).write_text("old version")
    done, install, _, trash = _run(tmp_path, None, "-File", str(given))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (install / EXE).read_text() == "MZ fake app"
    assert len(list(trash.iterdir())) == 1


@needs_pwsh
def test_bad_files_are_refused_and_nothing_changes(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / EXE).write_text("old version")
    mac = tmp_path / "mac.zip"
    with zipfile.ZipFile(mac, "w") as z:
        z.writestr("Open IPTV Player.app/Contents/MacOS/x", "x")
    for name, data in (("empty.exe", b""), ("notprogram.exe", b"hello"), ("junk.zip", b"junk")):
        bad = tmp_path / name
        bad.write_bytes(data)
        done, *_ = _run(tmp_path, None, "-File", str(bad))
        assert done.returncode != 0, name
    done, _, _, trash = _run(tmp_path, None, "-File", str(mac))
    assert done.returncode != 0 and "no Windows app" in done.stderr
    done, *_ = _run(tmp_path, None, "-File", str(tmp_path / "missing.zip"))
    assert done.returncode != 0 and "no such file" in done.stderr
    assert (tmp_path / "app" / EXE).read_text() == "old version"
    assert not trash.exists()
