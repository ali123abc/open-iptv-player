"""Is a newer release out? Asks the GitHub Releases API, at most once a day (ADR 0014).

The app only tells people and links to the release page; it never downloads or
installs anything itself. Every failure is logged and ignored: start-up never waits.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass
from datetime import timedelta

import httpx

from iptv_core.settings import Settings

log = logging.getLogger(__name__)

REPO = "ali123abc/open-iptv-player"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGES = f"https://github.com/{REPO}/releases/"
CHECK_EVERY = timedelta(days=1)
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Release:
    version: str
    url: str


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``"open-iptv-player-v1.2.3"`` or ``"1.2.3"`` -> ``(1, 2, 3)``; None if absent."""
    match = _VERSION.search(text or "")
    if match is None:
        return None
    major, minor, patch = (int(g) for g in match.groups())
    return major, minor, patch


def has_build_for(asset_names: list[str], platform: str) -> bool:
    """False only when the release lists downloads and none is for this platform.

    macOS is paused (issue #118), so a release can ship Windows only: Mac users must not be
    sent to a page with no Mac download. A release listing no files at all is announced.
    """
    if not asset_names:
        return True
    wanted = {"darwin": "macos", "win32": "windows"}.get(platform)
    if wanted is None:
        return True
    return any(wanted in name.lower() for name in asset_names)


def due(last_checked: float, now: float) -> bool:
    return now - last_checked >= CHECK_EVERY.total_seconds()


async def newer_release(
    current: str, http: httpx.AsyncClient | None = None, platform: str = sys.platform
) -> Release | None:
    """The latest published release if it is newer than ``current``, else None."""
    client = http or httpx.AsyncClient(timeout=10)
    try:
        resp = await client.get(
            LATEST_URL,
            headers={"Accept": "application/vnd.github+json"},
        )
        if resp.status_code != 200:
            log.info("Update check skipped: HTTP %s", resp.status_code)
            return None
        data = resp.json()
        tag = str(data.get("tag_name") or "")
        url = str(data.get("html_url") or "")
        assets = [str(a.get("name") or "") for a in data.get("assets") or []]
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.info("Update check skipped: %s", type(exc).__name__)
        return None
    finally:
        if http is None:
            await client.aclose()
    latest, installed = parse_version(tag), parse_version(current)
    if latest is None or installed is None or latest <= installed:
        return None
    if not url.startswith(RELEASE_PAGES):
        return None  # only ever link people to the project's own release pages
    if not has_build_for(assets, platform):
        return None
    return Release(".".join(map(str, latest)), url)


async def check(
    settings: Settings, now: float, current: str, http: httpx.AsyncClient | None = None
) -> Release | None:
    """The release to announce now, if any. Updates ``settings``; the caller saves them.

    Skips when turned off or checked within the day, and announces each version once.
    """
    if not settings.check_updates or not due(settings.update_checked_at, now):
        return None
    release = await newer_release(current, http)
    settings.update_checked_at = now
    if release is None or release.version == settings.notified_version:
        return None
    settings.notified_version = release.version
    return release
