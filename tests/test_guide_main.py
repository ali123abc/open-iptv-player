"""How the app hands the Guide tab its keys, plays from it and opens it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import flet as ft

from iptv_app.live_browser import RECENT
from iptv_app.main import App
from iptv_app.views.guide import GuideView
from iptv_core.models import LiveChannel

CH = LiveChannel(stream_id=1, name="Demo News", category_id="1")


class FakeGuideView(GuideView):
    def __init__(self) -> None:  # no widgets needed here
        self.opened = 0

    async def open(self) -> None:
        self.opened += 1


def _app(category: str | None = "1") -> tuple[App, list[str]]:
    calls: list[str] = []
    page = cast(ft.Page, SimpleNamespace(controls=[], theme_mode=None))
    app = App(page)

    class Browser:
        category_id = category

        async def record_play(self, channel: LiveChannel) -> None:
            calls.append("record")

    async def play_channel(channel: LiveChannel, **_: Any) -> None:
        calls.append("play")

    async def stop_football() -> None:
        return None

    app.live_view = cast(Any, SimpleNamespace(browser=Browser(), stop_football=stop_football))
    app.play_channel = play_channel  # type: ignore[method-assign]
    return app, calls


async def test_play_from_guide_records_then_plays() -> None:
    app, calls = _app()
    await app.play_from_guide(CH)
    assert calls == ["record", "play"]
    recent, calls = _app(RECENT)
    await recent.play_from_guide(CH)  # Recent would be reshuffled under the grid
    assert calls == ["play"]
    none, calls = _app()
    none.live_view = None
    await none.play_from_guide(CH)
    assert calls == ["play"]


def test_keys_go_to_the_guide_only_while_it_is_showing() -> None:
    app, _ = _app()
    view = FakeGuideView()
    other = ft.Container()
    app.guide_view, app.home = view, cast(ft.Control, object())
    page = cast(Any, app.page)
    app.section = ft.Container(view)
    page.controls = [app.home]
    assert app.guide_keys_target() is view
    app.section.content = other  # Settings, Search, Movies…
    assert app.guide_keys_target() is None
    app.section.content = view
    page.controls = [object()]  # a player or detail page is on screen
    assert app.guide_keys_target() is None
    page.controls = []
    assert app.guide_keys_target() is None


async def test_choosing_the_guide_tab_opens_it() -> None:
    app, _ = _app()
    view = FakeGuideView()
    app.sections = [view]
    app.section = cast(Any, SimpleNamespace(content=None, update=lambda: None))
    event = cast(Any, SimpleNamespace(control=SimpleNamespace(selected_index=0)))
    await app._section_changed(event)
    assert view.opened == 1 and app.section.content is view


async def test_channel_order_comes_from_the_list_opened_from() -> None:
    app, _ = _app()
    others = [CH, LiveChannel(stream_id=2, name="Sport"), LiveChannel(stream_id=3, name="Film")]
    app._open_ring(others[1], others)
    assert app.switcher is not None and app.switcher.ring.usable
    played: list[int] = []

    async def play(channel: LiveChannel, **_: Any) -> None:
        played.append(channel.stream_id)

    app.play_channel = play  # type: ignore[method-assign]
    await app._switch_channel(others[2])
    assert played == [3]
    # A switch that was waiting when the viewer opened another list or left is dropped.
    old = app.switcher
    app._open_ring(others[0], others)
    assert old is not app.switcher and old is not None
    await old._play(others[2])
    assert played == [3]
    app._stop_switcher()
    assert app.switcher is None
    app._open_ring(CH, [CH])  # a list of one has nothing to flip to
    assert app.switcher is not None and not app.switcher.ring.usable


async def test_the_guide_hands_over_its_own_channel_order() -> None:
    app, _ = _app()
    seen: list[Any] = []

    async def play_channel(channel: LiveChannel, **kwargs: Any) -> None:
        seen.append(kwargs.get("order"))

    app.play_channel = play_channel  # type: ignore[method-assign]
    row = [CH, LiveChannel(stream_id=2, name="Sport")]
    app.guide_view = cast(Any, SimpleNamespace(grid=SimpleNamespace(channels=row)))
    await app.play_from_guide(CH)
    assert seen == [row]
