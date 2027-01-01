"""scripts/install-mac.sh against a fake release list and fake zips, in temporary folders."""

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

SCRIPT = Path(__file__).parent.parent / "scripts" / "install-mac.sh"
APP = "Open IPTV Player.app"

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "curl", "unzip")),
    reason="needs bash, curl and unzip (the Mac script only runs on a Mac)",
)


def _app_zip(version: str = "new") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{APP}/Contents/MacOS/open-iptv-player", f"binary {version}")
        z.writestr("Licences/LICENSE", "licence")
    return buf.getvalue()


def _wrapped(inner: bytes) -> bytes:
    """What an Actions test build download looks like: a zip holding the release zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("open-iptv-player-macos.zip", inner)
    return buf.getvalue()


def _release(tag: str, assets: list[str], base: str, prerelease: bool = False) -> dict:
    return {
        "url": f"{base}/releases/1",
        "tag_name": tag,
        "draft": False,
        "prerelease": prerelease,
        "assets": [{"name": a, "browser_download_url": f"{base}/files/{tag}/{a}"} for a in assets],
    }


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
    install, downloads, trash = tmp_path / "apps", tmp_path / "dl", tmp_path / "trash"
    for d in (install, downloads):
        d.mkdir(exist_ok=True)
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "HOME": str(tmp_path / "home"),
        "IPTV_INSTALL_DIR": str(install),
        "IPTV_DOWNLOADS_DIR": str(downloads),
        "IPTV_TRASH_DIR": str(trash),
        "IPTV_NO_OPEN": "1",
        "IPTV_OTHER_APP_DIRS": "",  # never look at the real /Applications
        "TMPDIR": str(tmp_path),
    }
    if releases_url:
        env["IPTV_RELEASES_URL"] = releases_url
    bash = shutil.which("bash") or "bash"
    done = subprocess.run(  # noqa: S603  # our own script, fixed arguments
        [bash, str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60
    )
    return done, install, downloads, trash


def _publish(server: tuple[str, Path], releases: list[dict], files: dict[str, bytes]) -> str:
    base, root = server
    (root / "releases.json").write_text(json.dumps(releases, indent=2))
    for rel, data in files.items():
        path = root / "files" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return f"{base}/releases.json"


def test_installs_the_newest_release_with_a_mac_build_and_tidies_up(
    tmp_path: Path, server: tuple[str, Path]
) -> None:
    base = server[0]
    url = _publish(
        server,
        [
            _release("v1.1.0", ["open-iptv-player-windows.zip"], base),  # newest, Windows only
            _release("v1.0.5-rc", ["open-iptv-player-macos.zip"], base, prerelease=True),
            _release("v0.3.0", ["open-iptv-player-macos.zip", "x-windows.zip"], base),
        ],
        {"v0.3.0/open-iptv-player-macos.zip": _app_zip("v0.3.0")},
    )
    install = tmp_path / "apps"
    (install / APP / "Contents/MacOS").mkdir(parents=True)
    (install / APP / "Contents/MacOS/open-iptv-player").write_text("binary old")
    downloads = tmp_path / "dl"
    downloads.mkdir()
    (downloads / "open-iptv-player-macos (1).zip").write_text("old zip")
    (downloads / "Open-IPTV-Player-0.2.0-macos.dmg").write_text("old dmg")
    (downloads / "holiday.zip").write_text("not ours")
    done, install, downloads, trash = _run(tmp_path, url)
    assert done.returncode == 0, done.stderr
    assert "v0.3.0" in done.stdout  # says which version it installs
    assert (install / APP / "Contents/MacOS/open-iptv-player").read_text() == "binary v0.3.0"
    assert (downloads / "holiday.zip").exists()  # only this app's own files are touched
    names = sorted(p.name.rsplit(".", 1)[0] for p in trash.iterdir())
    assert len(names) == 3  # the old app and the two old downloads, in the Trash, not deleted
    assert any(n.startswith("open-iptv-player-macos (1).zip") for n in names)
    assert any(n.startswith("Open-IPTV-Player-0.2.0-macos.dmg") for n in names)
    assert any(n.startswith(APP) for n in names)


def test_says_so_when_no_release_has_a_mac_build(tmp_path: Path, server: tuple[str, Path]) -> None:
    base = server[0]
    url = _publish(server, [_release("v1.1.0", ["open-iptv-player-windows.zip"], base)], {})
    done, install, _, trash = _run(tmp_path, url)
    assert done.returncode == 2
    assert "No release has a Mac build" in done.stderr
    assert "Nothing was changed" in done.stderr
    assert list(install.iterdir()) == [] and not trash.exists()


def test_takes_a_downloaded_zip_even_when_wrapped_by_actions(tmp_path: Path) -> None:
    zip_path = tmp_path / "test-build.zip"
    zip_path.write_bytes(_wrapped(_app_zip("test")))
    done, install, *_ = _run(tmp_path, None, str(zip_path))
    assert done.returncode == 0, done.stderr
    assert (install / APP / "Contents/MacOS/open-iptv-player").read_text() == "binary test"
    assert zip_path.exists()  # the file you gave is never moved


def test_a_bad_file_leaves_the_current_install_alone(tmp_path: Path) -> None:
    install = tmp_path / "apps"
    (install / APP / "Contents/MacOS").mkdir(parents=True)
    (install / APP / "Contents/MacOS/open-iptv-player").write_text("binary old")
    bad = tmp_path / "windows.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("open-iptv-player.exe", "MZ")
    done, install, _, trash = _run(tmp_path, None, str(bad))
    assert done.returncode != 0 and "no Mac app" in done.stderr
    assert (install / APP / "Contents/MacOS/open-iptv-player").read_text() == "binary old"
    assert not trash.exists()
    empty = tmp_path / "empty.zip"
    empty.write_bytes(b"")
    done, *_ = _run(tmp_path, None, str(empty))
    assert done.returncode != 0
    done, *_ = _run(tmp_path, None, str(tmp_path / "missing.zip"))
    assert done.returncode != 0 and "no such file" in done.stderr


def test_never_changes_system_wide_protection() -> None:
    text = SCRIPT.read_text()
    for forbidden in ("spctl", "master-disable", "sudo", "csrutil", "defaults write"):
        assert forbidden not in text
    assert 'xattr -dr com.apple.quarantine "$target"' in text  # that one app only


def test_a_failed_download_leaves_everything_alone(
    tmp_path: Path, server: tuple[str, Path]
) -> None:
    base = server[0]
    # The release list names a file that is not on the server (404).
    url = _publish(server, [_release("v0.3.0", ["open-iptv-player-macos.zip"], base)], {})
    install = tmp_path / "apps"
    (install / APP / "Contents/MacOS").mkdir(parents=True)
    (install / APP / "Contents/MacOS/open-iptv-player").write_text("binary old")
    done, install, _, trash = _run(tmp_path, url)
    assert done.returncode != 0
    assert (install / APP / "Contents/MacOS/open-iptv-player").read_text() == "binary old"
    assert not trash.exists()


def test_a_zip_given_from_the_downloads_folder_is_not_trashed(tmp_path: Path) -> None:
    downloads = tmp_path / "dl"
    downloads.mkdir()
    given = downloads / "open-iptv-player-macos.zip"
    given.write_bytes(_app_zip())
    older = downloads / "open-iptv-player-macos (2).zip"
    older.write_bytes(b"old")
    done, *_ = _run(tmp_path, None, str(given))
    assert done.returncode == 0, done.stderr
    assert given.exists() and not older.exists()


def test_old_copies_in_other_folders_go_to_the_trash_with_distinct_names(tmp_path: Path) -> None:
    other = tmp_path / "other"
    (other / APP / "Contents/MacOS").mkdir(parents=True)
    install = tmp_path / "apps"
    (install / APP / "Contents/MacOS").mkdir(parents=True)
    zip_path = tmp_path / "new.zip"
    zip_path.write_bytes(_app_zip())
    env_dirs = str(other)
    # Same basename for both old copies, moved in the same second: the names must not clash.
    done = subprocess.run(  # noqa: S603  # our own script, fixed arguments
        [shutil.which("bash") or "bash", str(SCRIPT), str(zip_path)],
        env={
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "HOME": str(tmp_path / "home"),
            "IPTV_INSTALL_DIR": str(install),
            "IPTV_DOWNLOADS_DIR": str(tmp_path / "dl"),
            "IPTV_TRASH_DIR": str(tmp_path / "trash"),
            "IPTV_OTHER_APP_DIRS": env_dirs,
            "IPTV_NO_OPEN": "1",
            "TMPDIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    entries = sorted(p.name for p in (tmp_path / "trash").iterdir())
    assert len(entries) == 2 and len(set(entries)) == 2
    assert all(e.startswith(APP) for e in entries)
    assert not (other / APP).exists()
