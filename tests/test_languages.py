"""Preferred audio and subtitle languages: options for libmpv, saved settings, Settings screen."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from iptv_app.views.player import PlayerView
from iptv_app.views.settings import SettingsView
from iptv_core.languages import LANGUAGES, OFF, is_known, mpv_language_options
from iptv_core.settings import Settings, load_settings, save_settings

URL = "http://xtream.example.invalid/movie/demo_user/demo_pass/1.mkv"


def test_defaults_add_no_options() -> None:
    assert mpv_language_options("", "") == {}
    assert mpv_language_options("klingon", "xx") == {}


def test_audio_and_subtitle_languages_become_mpv_lists() -> None:
    options = mpv_language_options("fr", "en")
    assert options == {"alang": "fre,fra,fr", "slang": "eng,en"}


def test_subtitles_off_starts_with_none() -> None:
    assert mpv_language_options("", OFF) == {"sid": "no"}


def test_known_keys() -> None:
    assert all(is_known(k) for k in LANGUAGES)
    assert is_known("") and not is_known("zz")
    assert is_known(OFF, allow_off=True) and not is_known(OFF)


def test_languages_survive_a_save(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    save_settings(Settings(audio_language="de", subtitle_language=OFF), path)
    loaded = load_settings(path)
    assert (loaded.audio_language, loaded.subtitle_language) == ("de", OFF)
    assert load_settings(tmp_path / "none.json").audio_language == ""


@pytest.mark.asyncio
async def test_player_hands_languages_to_libmpv() -> None:
    async def back() -> None: ...

    player = PlayerView("Film", URL, back, mpv_options={"alang": "eng,en"})
    assert player.video.configuration.mpv_properties == {"alang": "eng,en"}
    assert PlayerView("Film", URL, back).video.configuration.mpv_properties == {}


@pytest.mark.asyncio
async def test_settings_screen_reports_both_choices() -> None:
    seen: list[tuple[str, str]] = []

    async def noop(*_: Any) -> None: ...

    async def languages(audio: str, subtitles: str) -> None:
        seen.append((audio, subtitles))

    view = SettingsView("late_show", True, True, noop, noop, noop, noop, "fr", "", languages)
    assert (view.audio.value, view.subtitles.value) == ("fr", "")
    view.subtitles.value = OFF
    await cast(Any, view.subtitles.on_select)(None)
    assert seen == [("fr", OFF)]
