"""User preferences, saved as JSON in the per-user config folder (never credentials)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal

from platformdirs import user_config_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError

APP_NAME = "open-iptv-player"

log = logging.getLogger(__name__)


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    live_format: Literal["ts", "m3u8"] = "ts"
    """Live stream container. ``ts`` on desktop, ``m3u8`` on iOS (ADR 0010)."""
    language_filter: Literal["english", "off"] = "english"
    """Hide non-English movie and series categories. Live TV is never filtered."""
    always_include: list[str] = Field(default_factory=list)
    always_exclude: list[str] = Field(default_factory=list)
    last_category: dict[Literal["live", "movie", "series"], str] = Field(default_factory=dict)
    """Category last opened per kind, to reopen where the user left off."""
    hidden_categories: dict[Literal["live", "movie", "series"], dict[str, str]] = Field(
        default_factory=dict
    )
    """Categories the user hid from the lists, per kind: category id to its name."""
    check_updates: bool = True
    """Look for a newer release on GitHub once a day (ADR 0014)."""
    update_checked_at: float = 0.0
    notified_version: str = ""
    """Newest release already announced, so each one is shown once."""
    autoplay_next: bool = True
    """Start the next episode a few seconds after one ends (cancellable)."""
    audio_language: str = ""
    """Preferred audio language key (``iptv_core.languages``); empty leaves it to the player."""
    subtitle_language: str = ""
    """Preferred subtitle language key, ``off`` for none, or empty for the player's choice."""
    theme: str = "late_show"
    """Key of the chosen theme (ADR 0013). The app falls back if it doesn't know it."""


def default_path() -> Path:
    return user_config_path(APP_NAME, appauthor=False) / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    """Saved settings, or defaults when the file is missing or unreadable."""
    path = path or default_path()
    try:
        return Settings.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValidationError, ValueError):
        log.warning("Settings file unreadable, using defaults")
        return Settings()


def save_settings(settings: Settings, path: Path | None = None) -> None:
    """Write atomically, so a crash mid-write never leaves a half-written file."""
    path = path or default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)
