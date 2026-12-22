"""Loading skeletons and the Try again button on Live TV and Movies, off-screen."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from iptv_app.live_browser import LiveBrowser
from iptv_app.views.live import LiveView
from iptv_app.views.parts import skeleton_rows, skeleton_tiles, try_again_button
from iptv_app.views.vod import VodView
from iptv_app.vod_browser import VodBrowser
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.models import Category

FAILED = "Couldn't load. Check your connection."


@pytest.fixture
def cat(tmp_path: Path) -> Iterator[Catalogue]:
    c = Catalogue(tmp_path / "c.sqlite3")
    yield c
    c.close()


async def _noop(*_: object) -> None:
    return None


def test_skeleton_helpers_make_placeholders() -> None:
    assert len(skeleton_rows(5)) == 5
    assert len(skeleton_tiles(7)) == 7
    assert not try_again_button(_noop).visible  # type: ignore[arg-type]


async def test_vod_first_load_shows_skeletons_then_retry_on_failure(
    cat: Catalogue, client: XtreamClient
) -> None:
    seen: list[int] = []

    class Browser(VodBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            seen.append(len(view.grid.controls))
            return FAILED

    view = VodView(Browser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    view.update = lambda: None  # type: ignore[method-assign]
    await view._sync(force=False)
    assert seen == [18]  # placeholders while loading
    assert view.grid.controls == []
    assert view.message.value == FAILED and view.retry.visible


async def test_vod_saved_list_shows_no_skeletons_and_no_retry(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("movie", [Category(category_id="1", category_name="Action")], {"1": []})
    seen: list[int] = []

    class Browser(VodBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            seen.append(len(view.grid.controls))
            return None

    view = VodView(Browser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    view.update = lambda: None  # type: ignore[method-assign]
    await view.browser.load_categories()
    await view._sync(force=False)
    assert seen == [0] and not view.retry.visible


async def test_live_first_load_shows_skeletons_then_retry_on_failure(
    cat: Catalogue, client: XtreamClient
) -> None:
    seen: list[int] = []

    class Browser(LiveBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            seen.append(len(view.channels.controls))
            return FAILED

    view = LiveView(
        Browser(cat, client), on_play=_noop, on_category_opened=_noop, on_sign_out=_noop
    )
    view.update = lambda: None  # type: ignore[method-assign]
    await view._sync(force=True)
    assert seen == [12]
    assert view.channels.controls == []
    assert view.retry.visible and view.message.value == FAILED


async def test_live_retry_recovers_and_ignores_clicks_while_updating(
    cat: Catalogue, client: XtreamClient
) -> None:
    calls: list[bool] = []

    class Browser(LiveBrowser):
        async def refresh_if_stale(self, force: bool = False, **_: Any) -> str | None:
            calls.append(force)
            if len(calls) == 1:
                return FAILED
            await view._refresh(None)  # type: ignore[arg-type]  # click mid-update: ignored
            return None

    view = LiveView(
        Browser(cat, client), on_play=_noop, on_category_opened=_noop, on_sign_out=_noop
    )
    view.update = lambda: None  # type: ignore[method-assign]
    await view._sync(force=True)
    assert view.retry.visible
    await view._refresh(None)  # type: ignore[arg-type]
    assert calls == [True, True]
    assert not view.retry.visible and view.message.value != FAILED


async def test_clear_search_button_shows_only_for_empty_results(
    cat: Catalogue, client: XtreamClient
) -> None:
    await cat.store("movie", [Category(category_id="1", category_name="Action")], {"1": []})
    view = VodView(VodBrowser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    view.update = lambda: None  # type: ignore[method-assign]
    await view.browser.load_categories()
    await view._show_categories()
    assert not view.clear.visible
    view.search_box.value = "zzzz"
    await view.browser.search("zzzz")
    view._show_items()
    assert view.clear.visible and view.message.value == "No movies match."
    await view._clear_search(None)  # type: ignore[arg-type]
    assert view.search_box.value == "" and not view.clear.visible


async def test_vod_first_load_reports_real_progress(cat: Catalogue, client: XtreamClient) -> None:
    from iptv_core.cache import SyncProgress

    shown: list[tuple[float | None, str]] = []

    class Browser(VodBrowser):
        async def refresh_if_stale(self, force: bool = False, on_progress: Any = None) -> None:
            for done, items in ((0, 0), (1, 5000), (2, 12000)):
                on_progress(SyncProgress("movie", done, 4, items))
                shown.append((view.progress.value, view.message.value or ""))

    view = VodView(Browser(cat, client, "movie"), on_open=_noop, on_category_opened=_noop)
    view.update = lambda: None  # type: ignore[method-assign]
    await view._sync(force=False)
    assert [v for v, _ in shown] == [0.0, 0.25, 0.5]
    assert "2 of 4 categories, 12,000 titles" in shown[-1][1]
    assert not view.progress.visible


def test_progress_text_and_fraction() -> None:
    from iptv_app.views.parts import sync_progress_fraction, sync_progress_text
    from iptv_core.cache import SyncProgress

    unknown = SyncProgress("live", 0, 0, 0)
    assert sync_progress_fraction(unknown) is None
    assert sync_progress_text("channels", unknown) == "Loading channels…"


async def test_live_first_load_reports_progress_only_when_nothing_saved(
    cat: Catalogue, client: XtreamClient
) -> None:
    from iptv_core.cache import SyncProgress

    class Browser(LiveBrowser):
        async def refresh_if_stale(self, force: bool = False, on_progress: Any = None) -> None:
            on_progress(SyncProgress("live", 1, 4, 900))
            shown.append((view.progress.value, view.message.value or ""))

    shown: list[tuple[float | None, str]] = []
    view = LiveView(
        Browser(cat, client), on_play=_noop, on_category_opened=_noop, on_sign_out=_noop
    )
    view.update = lambda: None  # type: ignore[method-assign]
    await view._sync(force=False)
    assert shown[0][0] == 0.25 and "1 of 4 categories, 900 titles" in shown[0][1]

    await cat.store("live", [Category(category_id="1", category_name="News")], {"1": []})
    await view.browser.load_categories()
    shown.clear()
    await view._sync(force=False)
    assert shown[0][0] is None  # a refresh of saved channels shows no counts


async def test_browser_passes_progress_through(
    cat: Catalogue, client: XtreamClient, api: Any
) -> None:
    api.get("/player_api.php").respond(json=[])
    seen: list[object] = []
    await VodBrowser(cat, client, "movie").refresh_if_stale(on_progress=seen.append)
    assert seen  # fired for the (empty) category list
