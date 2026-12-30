"""App.change_theme and the update switch, with the heavy parts stubbed."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import flet as ft
import pytest

from iptv_app import main
from iptv_app.main import App
from iptv_core.settings import Settings, load_settings, save_settings


class Closable:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> App:
    path = tmp_path / "settings.json"
    monkeypatch.setattr(main, "load_settings", lambda: Settings())
    monkeypatch.setattr(main, "save_settings", lambda s: save_settings(s, path))
    page = cast(ft.Page, SimpleNamespace(theme_mode=None, dark_theme=None, fonts=None))
    a = App(page)
    a.client = cast(Any, object())
    a.settings_path = path  # type: ignore[attr-defined]
    return a


def _stub_rebuild(app: App, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {"applied": [], "started": 0, "guide": 0}

    class Live(Closable):
        async def start(self) -> None:
            seen["started"] += 1

    new_live = Live()

    def build(selected: int = 0) -> Any:
        seen["selected"] = selected
        return new_live

    async def guide() -> None:
        seen["guide"] += 1

    monkeypatch.setattr(app, "_build_home", build)
    monkeypatch.setattr(app, "_guide_to_screen", guide)
    monkeypatch.setattr(main, "apply_theme", lambda page, theme: seen["applied"].append(theme.key))
    seen["new_live"] = new_live
    return seen


async def test_a_theme_change_saves_applies_and_rebuilds(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _stub_rebuild(app, monkeypatch)
    old_live, old_vod = Closable(), Closable()
    app.live_view = cast(Any, old_live)
    app.sections = [cast(Any, old_live), cast(Any, old_vod)] + [ft.Container()] * 3
    monkeypatch.setattr(main, "VodView", Closable)
    monkeypatch.setattr(main, "SearchView", Closable)
    await app.change_theme("signal")
    assert app.settings.theme == "signal"
    assert load_settings(app.settings_path).theme == "signal"  # type: ignore[attr-defined]
    assert seen["applied"] == ["signal"]
    assert seen["selected"] == 4 and seen["started"] == 0 and seen["guide"] == 1
    assert old_live.closed and old_vod.closed
    assert app.live_view is seen["new_live"]


@pytest.mark.parametrize("key", ["nonsense", "late_show"])
async def test_unknown_or_current_theme_does_nothing(
    app: App, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    seen = _stub_rebuild(app, monkeypatch)
    await app.change_theme(key)
    assert seen["applied"] == [] and not app.settings_path.exists()  # type: ignore[attr-defined]


async def test_signed_out_or_playing_does_nothing(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _stub_rebuild(app, monkeypatch)
    app.streams._current = cast(Any, object())
    await app.change_theme("ident")
    app.streams._current = None
    app.client = None
    await app.change_theme("ident")
    assert seen["applied"] == [] and app.settings.theme == "late_show"


async def test_update_switch_is_saved(app: App) -> None:
    await app.set_check_updates(False)
    assert load_settings(app.settings_path).check_updates is False  # type: ignore[attr-defined]


async def test_a_failed_save_does_not_break_the_switch(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(_: Settings) -> None:
        raise OSError("disk")

    monkeypatch.setattr(main, "save_settings", boom)
    await app.set_check_updates(False)
    assert app.settings.check_updates is False


async def test_an_empty_choice_is_ignored() -> None:
    from iptv_app.views.settings import SettingsView

    async def never(*_: object) -> None:
        raise AssertionError

    view = SettingsView("late_show", True, True, never, never, never, never)
    view.themes.value = None
    await cast(Any, view.themes.on_change)(None)


async def test_switching_theme_with_the_real_screens_off_the_page(
    app: App, client: Any, tmp_path: Path
) -> None:
    """The settings page is on screen, so Live, Movies and Series are not: none may be updated."""
    from iptv_app.views.downloads import DownloadsView
    from iptv_app.views.guide import GuideView
    from iptv_app.views.live import LiveView
    from iptv_app.views.search import SearchView
    from iptv_app.views.sports import SportsView
    from iptv_app.views.vod import VodView
    from iptv_core.cache import Catalogue

    catalogue = Catalogue(tmp_path / "c.sqlite3")
    page = cast(Any, app.page)
    page.controls = []
    page.add = lambda view: page.controls.append(view)
    app.client, app.catalogue = client, catalogue
    try:
        app._build_home(selected=6)  # as after sign-in, then the Settings section opened
        await app.change_theme("ident")  # raised "Control must be added to the page first"
        assert app.settings.theme == "ident" and app.live_view is app.sections[0]
        assert [type(s) for s in app.sections] == [
            LiveView,
            GuideView,
            SportsView,
            VodView,
            VodView,
            SearchView,
            DownloadsView,
            type(app.sections[7]),
        ]
        live = cast(LiveView, app.sections[0])
        assert live._started is False  # loads when its section is opened
        assert all(not s._started for s in app.sections if isinstance(s, VodView))
    finally:
        catalogue.close()


async def test_autoplay_setting_is_saved(app: App) -> None:
    assert app.settings.autoplay_next is True  # on by default
    await app.set_autoplay(False)
    assert load_settings(app.settings_path).autoplay_next is False  # type: ignore[attr-defined]


async def test_language_choices_are_saved_and_bad_keys_refused(app: App) -> None:
    await app.set_languages("fr", "off")
    saved = load_settings(app.settings_path)  # type: ignore[attr-defined]
    assert (saved.audio_language, saved.subtitle_language) == ("fr", "off")
    await app.set_languages("zz", "")  # unknown language
    await app.set_languages("off", "")  # "off" only means something for subtitles
    saved = load_settings(app.settings_path)  # type: ignore[attr-defined]
    assert (saved.audio_language, saved.subtitle_language) == ("fr", "off")


def test_older_settings_without_languages_load_with_defaults(tmp_path: Path) -> None:
    path = tmp_path / "old.json"
    path.write_text('{"theme": "late_show", "retired_key": 1}', encoding="utf-8")
    loaded = load_settings(path)
    assert (loaded.audio_language, loaded.subtitle_language) == ("", "")
