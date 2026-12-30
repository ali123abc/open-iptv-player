"""Live TV with the guide: now-playing rows and the guide source dialog, off-screen."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import flet as ft
import pytest
import respx

from iptv_app.guide_service import Guide
from iptv_app.live_browser import LiveBrowser
from iptv_app.views import live
from iptv_app.views.live import LiveView, _logo
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.guide import GuideStore
from iptv_core.models import Category, LiveChannel

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T1830 = datetime(2026, 12, 21, 18, 30, tzinfo=UTC).timestamp()
NEWS = LiveChannel(stream_id=1, name="UK | Demo News HD", category_id="1")
OTHER = LiveChannel(stream_id=2, name="Demo Unknown", category_id="1")


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


@pytest.fixture
async def guide(tmp_path: Path) -> Guide:
    store = GuideStore(tmp_path / "guide.sqlite3", clock=lambda: T1830)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    return Guide(store, URL)


async def _noop(*_: object) -> None:
    return None


def _view(cat: Catalogue, client: XtreamClient, **kw: object) -> LiveView:
    view = LiveView(
        LiveBrowser(cat, client),
        on_play=_noop,
        on_category_opened=_noop,
        on_sign_out=_noop,
        **kw,  # type: ignore[arg-type]
    )
    view.update = lambda: None  # type: ignore[method-assign]  # not on a page
    return view


@pytest.fixture(autouse=True)
def at_1830(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "clock", lambda: T1830)


async def test_a_nonsense_guide_time_never_stops_playback(
    cat: Catalogue,
    client: XtreamClient,
    guide: Guide,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_: float) -> time.struct_time:
        raise OSError(22, "Invalid argument")  # Windows, for years past 3000

    played: list[LiveChannel] = []

    async def play(channel: LiveChannel) -> None:
        played.append(channel)

    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [NEWS]})
    view = _view(cat, client)
    view.on_play = play
    await view.browser.load_categories()
    await view._show_categories()
    monkeypatch.setattr("iptv_app.guide_service.time.localtime", refuse)
    await view.guide_updated(guide)
    row = cast(ft.ListTile, view.channels.controls[0])
    await row.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
    assert played == [NEWS]
    monkeypatch.undo()
    guide.store.close()


async def test_rows_show_what_is_on_now(
    cat: Catalogue, client: XtreamClient, guide: Guide, monkeypatch: pytest.MonkeyPatch
) -> None:
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [NEWS, OTHER]})
    view = _view(cat, client)
    await view.browser.load_categories()
    await view._show_categories()
    assert all(isinstance(r, ft.ListTile) and r.subtitle is None for r in view.channels.controls)
    await view.guide_updated(guide)
    news, other = view.channels.controls
    assert isinstance(news, ft.ListTile) and isinstance(news.subtitle, ft.Text)
    assert news.subtitle.value == "Evening Demo Bulletin"
    assert isinstance(news.trailing, ft.Row)
    until, bar = cast(ft.Column, news.trailing.controls[0]).controls
    stop = datetime(2026, 12, 21, 19, 0, tzinfo=UTC).astimezone()
    assert isinstance(until, ft.Text) and until.value == f"Until {stop:%H:%M}"
    assert isinstance(bar, ft.ProgressBar) and bar.value == pytest.approx(0.5)
    monkeypatch.setattr(live, "clock", lambda: T1830 + 900)
    view._show_channels()
    news = cast(ft.ListTile, view.channels.controls[0])
    bar = cast(ft.Column, cast(ft.Row, news.trailing).controls[0]).controls[1]
    assert isinstance(bar, ft.ProgressBar) and bar.value == pytest.approx(0.75)
    monkeypatch.setattr(live, "clock", lambda: T1830 + 1800)
    view._show_channels()  # the programme has ended
    assert cast(ft.ListTile, view.channels.controls[0]).subtitle is None
    monkeypatch.setattr(live, "clock", lambda: T1830)
    assert isinstance(other, ft.ListTile) and other.subtitle is None
    await view.guide_updated(None)  # guide turned off: rows go back to plain
    assert all(isinstance(r, ft.ListTile) and r.subtitle is None for r in view.channels.controls)
    guide.store.close()


async def test_guide_dialog_saves_the_typed_source(cat: Catalogue, client: XtreamClient) -> None:
    saved: list[str] = []

    async def on_source(url: str) -> None:
        saved.append(url)

    view = _view(cat, client, on_guide_source=on_source)
    dialog = view.guide_dialog()
    assert isinstance(dialog.content, ft.Column)
    field = dialog.content.controls[1]
    assert isinstance(field, ft.TextField) and field.password and field.value == ""
    field.value = URL
    save = dialog.actions[1]
    assert isinstance(save, ft.TextButton) and save.on_click is not None
    await save.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
    assert saved == [URL] and dialog.open is False


async def test_new_rows_get_the_guide_in_the_background(
    cat: Catalogue, client: XtreamClient, guide: Guide
) -> None:
    sport = LiveChannel(stream_id=3, name="Demo News +1", category_id="2")
    cats = [
        Category(category_id="1", category_name="A"),
        Category(category_id="2", category_name="B"),
    ]
    await cat.store("live", cats, {"1": [OTHER], "2": [NEWS, sport]})
    view = _view(cat, client)
    await view.browser.load_categories()
    await view._show_categories()
    await view.guide_updated(guide)
    await view._open("2")  # rows drawn at once, guide looked up afterwards
    assert view._guide_task is not None
    await view._guide_task
    news = view.channels.controls[0]
    assert isinstance(news, ft.ListTile) and isinstance(news.subtitle, ft.Text)
    task = view._guide_task
    view._show_channels()  # every name already looked up: no new task
    assert view._guide_task is task
    guide.store.close()


async def test_cancel_leaves_the_source_alone(cat: Catalogue, client: XtreamClient) -> None:
    saved: list[str] = []

    async def on_source(url: str) -> None:
        saved.append(url)

    dialog = _view(cat, client, on_guide_source=on_source).guide_dialog()
    cancel = dialog.actions[0]
    assert isinstance(cancel, ft.TextButton) and cancel.on_click is not None
    await cancel.on_click(None)  # type: ignore[arg-type, func-returns-value, misc]
    assert saved == [] and dialog.open is False


def test_channels_without_a_logo_line_up_with_the_rest() -> None:
    plain = _logo(OTHER)
    with_logo = _logo(OTHER.model_copy(update={"stream_icon": "http://img.example.invalid/l.png"}))
    assert isinstance(plain, ft.Container) and isinstance(with_logo, ft.Container)
    assert (plain.width, plain.height) == (with_logo.width, with_logo.height)
    assert isinstance(with_logo.content, ft.Image) and with_logo.content.error_content is not None


async def test_rows_use_the_channels_guide_id(
    cat: Catalogue, client: XtreamClient, guide: Guide
) -> None:
    odd = LiveChannel(
        stream_id=3, name="XX: Another name", category_id="1", epg_channel_id="demo-news"
    )
    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": [odd]})
    view = _view(cat, client)
    await view.browser.load_categories()
    await view._show_categories()
    await view.guide_updated(guide)
    row = cast(ft.ListTile, view.channels.controls[0])
    assert isinstance(row.subtitle, ft.Text) and row.subtitle.value == "Evening Demo Bulletin"
    guide.store.close()
