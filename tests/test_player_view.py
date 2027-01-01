"""The player screen off-screen: its controls, error card and release."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import flet as ft
import flet_video as fv  # type: ignore[import-untyped]
import pytest

from iptv_app.main import App
from iptv_app.playback import OneStream
from iptv_app.views.player import PlayerView
from iptv_core import XtreamClient
from iptv_core.models import LiveChannel, Movie
from iptv_core.settings import Settings

URL = "http://xtream.example.invalid/live/demo_user/demo_pass/1.ts"
NORMAL, FULLSCREEN = fv.VideoControlsMode.NORMAL, fv.VideoControlsMode.FULLSCREEN


def _player(live: bool = False) -> tuple[PlayerView, list[str]]:
    went_back: list[str] = []

    async def back() -> None:
        went_back.append("back")

    return PlayerView("Demo News", URL, back, live=live), went_back


@pytest.mark.parametrize("mode", [NORMAL, FULLSCREEN])
def test_only_movies_and_episodes_can_be_moved_through(mode: fv.VideoControlsMode) -> None:
    for live in (True, False):
        controls = _player(live)[0].video.controls[mode]
        assert controls.display_seek_bar is not live
        positions = [
            c for c in controls.bottom_button_bar if isinstance(c, fv.VideoPositionIndicator)
        ]
        assert bool(positions) is not live
        badges = [c.content for c in controls.bottom_button_bar if isinstance(c, ft.Container)]
        assert [b.value for b in badges if isinstance(b, ft.Text)] == (["Live"] if live else [])
        assert controls.seek_bar_position_color == ft.Colors.PRIMARY
        assert controls.volume_bar_active_color == ft.Colors.ON_SURFACE


async def test_back_is_in_the_window_controls() -> None:
    player, went_back = _player()
    button = player.video.controls[NORMAL].top_button_bar[0]
    assert isinstance(button, ft.IconButton)
    await cast(Any, button.on_click)(None)
    assert went_back == ["back"]
    # Leaving from full screen would strand its window, so there is no Back there.
    top = player.video.controls[FULLSCREEN].top_button_bar
    assert not any(isinstance(c, ft.IconButton) for c in top)


def test_each_set_of_controls_has_its_own_guide_line() -> None:
    player, _ = _player()
    for mode, guide in zip((NORMAL, FULLSCREEN), player.guides, strict=True):
        heading = player.video.controls[mode].top_button_bar[-1]
        assert heading.content.controls == [heading.content.controls[0], guide]
        assert heading.content.controls[0].value == "Demo News"
        assert heading.max_width  # long titles are cut short inside the bar


async def test_error_card_explains_and_goes_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ft.Container, "update", lambda self: None)  # not on a page
    player, went_back = _player()
    assert not player.error_card.visible
    player.video.on_error(SimpleNamespace(data=f"Failed to open {URL}"))
    assert player.error_card.visible
    assert "couldn't be played" in player.error.value and "demo_pass" not in player.error.value
    button = cast(ft.Column, player.error_card.content).controls[-1]
    assert isinstance(button, ft.FilledButton)
    await cast(Any, button.on_click)(None)
    assert went_back == ["back"]


async def test_release_stops_and_drops_the_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[bool] = []

    async def stop(self: fv.Video) -> None:
        stopped.append(True)

    monkeypatch.setattr(fv.Video, "stop", stop)
    monkeypatch.setattr(PlayerView, "page", None)
    player, _ = _player()
    await player.release()
    assert stopped == [True] and player.video.playlist == [] and player.content is None


async def test_app_plays_channels_as_live_and_releases_on_back(
    client: XtreamClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    released: list[str] = []
    shown: list[object] = []

    async def release(self: PlayerView) -> None:
        released.append(self.title)

    monkeypatch.setattr(PlayerView, "release", release)
    app = App.__new__(App)  # the real one needs a page
    app.client, app.settings, app.streams = client, Settings(), OneStream()
    app.guide = app._player_guide_task = app.detail_view = None
    app.live_view = app.switcher = app.guide_view = app.mini = None
    app.home = ft.Row()
    monkeypatch.setattr(app, "show", shown.append)

    def seek_bars() -> set[bool]:
        player = shown[-1]
        assert isinstance(player, PlayerView) and app.streams.current is player
        return {c.display_seek_bar for c in player.video.controls.values()}

    await app.play_channel(LiveChannel(stream_id=1, name="Demo News"))
    assert seek_bars() == {False}
    await app.play("Demo Film", client.movie_url(Movie(stream_id=2, name="Demo Film")))
    assert seek_bars() == {True} and released == ["Demo News"]
    await app.back_from_player()
    assert released == ["Demo News", "Demo Film"]
    assert app.streams.current is None and shown[-1] is app.home


async def test_subtitle_button_toggles_and_live_has_none() -> None:
    assert _player(live=True)[0].subtitle_buttons == []
    player, _ = _player()
    for mode, button in zip((NORMAL, FULLSCREEN), player.subtitle_buttons, strict=True):
        assert button in player.video.controls[mode].bottom_button_bar
    await player.toggle_subtitles()
    assert player.video.subtitle_track == fv.VideoSubtitleTrack.none()
    assert all(b.icon == ft.Icons.SUBTITLES_OFF for b in player.subtitle_buttons)
    assert all(b.tooltip == "Show subtitles" for b in player.subtitle_buttons)
    await player.toggle_subtitles()
    assert player.video.subtitle_track == fv.VideoSubtitleTrack.auto()
    assert all(b.icon == ft.Icons.SUBTITLES for b in player.subtitle_buttons)


def _mini_player(live: bool = True) -> PlayerView:
    async def back() -> None: ...

    return PlayerView("Demo News", URL, back, live=live, mini=True)


def test_the_corner_player_is_small_live_only_and_has_its_own_bars() -> None:
    mini = _mini_player()
    assert mini.mini and not mini.expand
    assert (mini.width, mini.height, mini.right, mini.bottom) == (320, 180, 16, 16)
    bars = mini.video.controls
    assert set(bars) == {NORMAL, FULLSCREEN} and not bars[NORMAL].display_seek_bar
    assert not _mini_player(live=False).mini  # films are never put in the corner
    big, _ = _player(live=True)
    assert big.mini is False and big.expand


def test_the_big_live_player_offers_the_small_window_and_the_corner_one_does_not() -> None:
    async def back() -> None: ...

    async def minimise() -> None: ...

    with_button = PlayerView("Demo News", URL, back, live=True, on_minimise=minimise)
    assert any(c.tooltip == "Keep watching in a small window" for c in with_button._extras(0))
    assert not _player(live=True)[0]._extras(0)  # nothing wired: no button
    film = PlayerView("Demo Film", URL, back, live=False, on_minimise=minimise)
    tips = [getattr(c, "tooltip", "") for c in film._extras(0)]
    assert "Keep watching in a small window" not in tips


async def test_minimise_expand_and_close_keep_one_stream_and_the_small_window(
    monkeypatch: pytest.MonkeyPatch, client: XtreamClient
) -> None:
    events: list[str] = []

    async def release(self: PlayerView) -> None:
        events.append(f"release {'mini' if self.mini else 'big'}")

    monkeypatch.setattr(PlayerView, "release", release)
    page = SimpleNamespace(overlay=[], controls=[], update=lambda: None, add=lambda v: None)
    page.add = page.controls.append
    app = App.__new__(App)
    app.page = cast(Any, page)
    app.client, app.settings, app.streams = client, Settings(), OneStream()
    app.guide = app._player_guide_task = app.detail_view = None
    app.live_view = app.switcher = app.guide_view = app.mini = None
    app.downloads = None
    app.home = ft.Row()
    app.live_channel = None

    await app.play_channel(LiveChannel(stream_id=1, name="Demo News"))
    big = app.streams.current
    assert isinstance(big, PlayerView) and not big.mini and page.controls == [big]

    await app.minimise_player()  # big one released first, then the small one opens
    small = app.streams.current
    assert events == ["release big"]
    assert isinstance(small, PlayerView) and small.mini and page.overlay == [small]
    assert page.controls == [app.home] and app.mini is small

    await app.play("Demo Film", client.movie_url(Movie(stream_id=2, name="Demo Film")))
    assert page.overlay == [] and app.mini is None  # a film takes over the screen
    assert events == ["release big", "release mini"]

    await app.play_channel(LiveChannel(stream_id=1, name="Demo News"))
    await app.minimise_player()
    await app.expand_mini()  # the corner player is released, a full one opens
    assert page.overlay == [] and not cast(PlayerView, app.streams.current).mini

    await app.minimise_player()
    await app.close_mini()
    assert app.streams.current is None and page.overlay == [] and app.mini is None


async def test_the_small_window_survives_other_screens_and_back_is_safe(
    monkeypatch: pytest.MonkeyPatch, client: XtreamClient
) -> None:
    released: list[str] = []

    async def release(self: PlayerView) -> None:
        released.append(self.title)

    monkeypatch.setattr(PlayerView, "release", release)
    page = SimpleNamespace(overlay=[], controls=[], update=lambda: None)
    page.add = page.controls.append
    app = App.__new__(App)
    app.page = cast(Any, page)
    app.client, app.settings, app.streams = client, Settings(), OneStream()
    app.guide = app._player_guide_task = app.detail_view = None
    app.live_view = app.switcher = app.guide_view = app.mini = None
    app.downloads = None
    app.home = ft.Row()
    app.live_channel = None
    app.section = ft.Container()
    await app.minimise_player()  # nothing is playing: nothing opens
    assert app.streams.current is None and page.overlay == []

    await app.play_channel(LiveChannel(stream_id=1, name="Demo News"))
    await app.minimise_player()
    small = app.streams.current
    app.show(ft.Row())  # a detail page or another screen
    assert page.overlay == [small] and app.streams.current is small and released == ["Demo News"]
    await app.back_to_home()  # leaving that page must not stop the small window
    assert page.overlay == [small] and app.streams.current is small
    await app.back_from_player()
    assert page.overlay == [] and app.streams.current is None


async def test_the_small_players_buttons_call_expand_and_close() -> None:
    calls: list[str] = []

    async def back() -> None:
        calls.append("close")

    async def expand() -> None:
        calls.append("expand")

    mini = PlayerView("Demo News", URL, back, live=True, mini=True, on_expand=expand)
    assert mini._on_step is None  # no channel stepping in the corner
    top = mini.video.controls[NORMAL].top_button_bar
    buttons = {c.tooltip: c for c in top if isinstance(c, ft.IconButton)}
    await cast(Any, buttons["Full size"].on_click)(None)
    await cast(Any, buttons["Close"].on_click)(None)
    assert calls == ["expand", "close"]
