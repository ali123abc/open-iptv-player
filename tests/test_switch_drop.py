"""A channel switch the viewer has left must never open a stream (one connection)."""

from __future__ import annotations

import asyncio
from typing import Any

import flet as ft
import pytest

from iptv_app.main import App
from iptv_app.playback import OneStream
from iptv_core.settings import Settings

URL = "http://xtream.example.invalid/live/demo_user/demo_pass/1.ts"


def _app(shown: list[object], monkeypatch: pytest.MonkeyPatch) -> App:
    app = App.__new__(App)  # the real one needs a page
    app.client, app.settings, app.streams = None, Settings(), OneStream()
    app.progress = app.downloads = app.detail_view = app._player_guide_task = None
    app.home = ft.Row()
    app.live_view = app.switcher = app.guide_view = None
    monkeypatch.setattr(app, "show", shown.append)
    return app


async def test_a_switch_no_longer_wanted_opens_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[object] = []
    app = _app(shown, monkeypatch)
    await app.play("News", URL, live=True, wanted=lambda: False)
    assert shown == [] and app.streams.current is None


async def test_leaving_while_the_switch_waits_for_the_lock_opens_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Back is pressed after the switch started but before the stream opens."""
    shown: list[object] = []
    app = _app(shown, monkeypatch)
    wanted = True

    async def slow_pause() -> None:
        nonlocal wanted
        await asyncio.sleep(0.01)
        wanted = False  # the viewer pressed Back during this wait

    app.downloads = type("D", (), {"pause": staticmethod(slow_pause)})()  # type: ignore[assignment]
    await app.play("News", URL, live=True, wanted=lambda: wanted)
    assert shown == [] and app.streams.current is None


async def test_a_wanted_switch_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[Any] = []
    app = _app(shown, monkeypatch)
    await app.play("News", URL, live=True, wanted=lambda: True)
    assert len(shown) == 1 and app.streams.current is shown[0]
