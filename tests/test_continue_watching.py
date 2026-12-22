"""Continue watching: stored progress paired with recent titles, shown and resumed."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, cast

import flet as ft
import pytest

from iptv_app.detail import SeriesDetail
from iptv_app.views.detail import MovieDetailView, SeriesDetailView
from iptv_app.views.vod import NOTHING_STARTED, VodView
from iptv_app.vod_browser import CONTINUE, VodBrowser, continue_watching
from iptv_core import XtreamClient
from iptv_core.cache import Catalogue
from iptv_core.models import Movie, Series, SeriesInfo
from iptv_core.progress import Progress, ProgressStore, episode_key, movie_key
from iptv_core.recents import Recents

FILM, OTHER_FILM = Movie(stream_id=1, name="Demo Film"), Movie(stream_id=2, name="Other Film")
SHOW = Series(series_id=7, name="Demo Show")


def _p(key: str, at: float, position: float = 600, duration: float = 6000) -> Progress:
    return Progress(key, position, duration, at)


async def _noop(*_: object) -> None: ...


def test_movies_match_by_id_and_most_recent_comes_first() -> None:
    entries = [_p(movie_key(1), 10), _p(movie_key(2), 20), _p(movie_key(99), 30)]
    found = continue_watching("movie", entries, {}, [FILM, OTHER_FILM])
    # 99 was never opened from here (no recent title), so there is nothing to open for it
    assert [m.stream_id for m, _ in found if isinstance(m, Movie)] == [2, 1]


def test_an_episode_counts_for_its_series_once_by_its_latest_entry() -> None:
    entries = [_p(episode_key(11), 10), _p(episode_key(12), 20), _p(episode_key(13), 5)]
    links = {episode_key(11): 7, episode_key(12): 7}  # 13 has no recorded series
    found = continue_watching("series", entries, links, [SHOW])
    assert len(found) == 1 and found[0][1].key == episode_key(12)


def test_kinds_do_not_mix() -> None:
    entries = [_p(movie_key(1), 10), _p(episode_key(11), 20)]
    assert continue_watching("series", entries, {}, [SHOW]) == []
    assert [p.key for _, p in continue_watching("movie", entries, {}, [FILM])] == [movie_key(1)]
    assert continue_watching("movie", [entries[1]], {episode_key(11): 7}, [FILM]) == []


@pytest.fixture
async def stores(tmp_path: Path) -> AsyncIterator[tuple[ProgressStore, Recents, Catalogue]]:
    progress, recents = ProgressStore(tmp_path / "p.sqlite3"), Recents(tmp_path / "r.sqlite3")
    cat = Catalogue(tmp_path / "c.sqlite3")
    yield progress, recents, cat
    progress.close()
    recents.close()
    cat.close()


async def test_series_links_are_kept_and_cleaned_with_their_progress(
    stores: tuple[ProgressStore, Recents, Catalogue],
) -> None:
    progress = stores[0]
    await progress.save(episode_key(11), 100, 3000)
    await progress.link_series(episode_key(11), 7)
    assert await progress.series_of([episode_key(11), episode_key(12)]) == {episode_key(11): 7}
    await progress.save(episode_key(11), 2990, 3000)  # finished: leaves Continue watching
    assert await progress.series_of([episode_key(11)]) == {}


async def test_browser_lists_started_titles_with_their_progress(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    progress, recents, cat = stores
    browser = VodBrowser(cat, client, "series", recents=recents, progress=progress)
    assert browser.sidebar()[0].category_id == CONTINUE
    assert VodBrowser(cat, client, "series", recents=recents).sidebar()[0].category_id != CONTINUE
    await browser.open_category(CONTINUE)
    assert browser.items == []  # nothing started yet
    await recents.record_title(SHOW, "2. Second")
    await progress.save(episode_key(12), 1500, 3000)
    await progress.link_series(episode_key(12), 7)
    await browser.open_category(CONTINUE)
    assert browser.items == [SHOW] and browser.fractions == {7: 0.5} and browser.notes[7]


async def test_tile_has_a_progress_bar_and_opens_by_resuming(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    progress, recents, cat = stores
    browser = VodBrowser(cat, client, "movie", recents=recents, progress=progress)
    opened: list[str] = []

    async def on_open(item: Any) -> None:
        opened.append("open")

    async def on_resume(item: Any) -> None:
        opened.append("resume")

    view = VodView(browser, on_open, _noop, on_resume=on_resume)
    await recents.record_title(FILM)
    await progress.save(movie_key(1), 3000, 6000)
    await browser.open_category(CONTINUE)
    view._show_items()
    tile = cast(ft.Container, view.grid.controls[0])
    bars = [c for c in cast(ft.Column, tile.content).controls if isinstance(c, ft.ProgressBar)]
    assert [b.value for b in bars] == [0.5]
    await cast(Any, tile.on_click)(None)
    assert opened == ["resume"]
    # Elsewhere a tile just opens, with no bar.
    browser.category_id = "1"
    plain = cast(ft.Container, view._tile(FILM))
    assert not any(isinstance(c, ft.ProgressBar) for c in cast(ft.Column, plain.content).controls)
    await cast(Any, plain.on_click)(None)
    assert opened == ["resume", "open"]


async def test_empty_state_has_its_own_message(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    progress, recents, cat = stores
    browser = VodBrowser(cat, client, "movie", recents=recents, progress=progress)
    view = VodView(browser, _noop, _noop)
    await browser.open_category(CONTINUE)
    view._show_items()
    assert view.message.value == NOTHING_STARTED


async def test_movie_resume_plays_from_the_saved_position(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    from iptv_app.detail import MovieDetail

    progress = stores[0]
    await progress.save(movie_key(1), 1234, 6000)
    played: list[dict[str, Any]] = []

    async def on_play(title: str, url: str, **kw: Any) -> None:
        played.append(kw)

    view = MovieDetailView(MovieDetail(client, FILM), on_play, _noop, progress)
    await view.refresh_progress()
    await view.resume()
    assert played == [{"key": movie_key(1), "start": 1234.0}]


async def test_series_resume_plays_the_episode_watched_last(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    progress = stores[0]
    await progress.save(episode_key(11), 100, 3000)
    await progress.save(episode_key(21), 200, 3000)  # watched last, in season 2
    played: list[tuple[str, dict[str, Any]]] = []

    async def on_play(title: str, url: str, **kw: Any) -> None:
        played.append((title, kw))

    detail = SeriesDetail(client, SHOW)
    detail.info = SeriesInfo.model_validate(
        {
            "episodes": {
                "1": [{"id": 11, "episode_num": 1, "title": "One"}],
                "2": [{"id": 21, "episode_num": 1, "title": "Two"}],
            }
        }
    )
    view = SeriesDetailView(detail, on_play, _noop, progress)
    await view.resume()
    assert played[0][0] == "Demo Show: 1. Two"
    assert played[0][1]["key"] == episode_key(21) and played[0][1]["start"] == 200.0


def _app(client: XtreamClient, progress: ProgressStore, played: list[dict[str, Any]]) -> Any:
    from iptv_app.main import App
    from iptv_core.settings import Settings

    app = App.__new__(App)  # the real one needs a page
    app.client, app.settings, app.progress = client, Settings(), progress
    app.sections, app.section, app.detail_view = [], ft.Container(), None
    app.show = lambda view: None  # type: ignore[method-assign]

    async def play(title: str, url: str, **kw: Any) -> None:
        played.append({"title": title, **kw})

    app.play = play  # type: ignore[method-assign]
    return app


async def test_app_resumes_a_title_opened_from_continue_watching(
    stores: tuple[ProgressStore, Recents, Catalogue],
    client: XtreamClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resumed: list[str] = []

    async def start(self: Any) -> None: ...

    async def resume(self: Any) -> None:
        resumed.append(type(self).__name__)

    for view in (MovieDetailView, SeriesDetailView):
        monkeypatch.setattr(view, "start", start)
        monkeypatch.setattr(view, "resume", resume)
    app = _app(client, stores[0], [])
    await app.resume_title(FILM)
    await app.resume_title(SHOW)
    await app.open_title(FILM)  # a plain open does not start playing
    assert resumed == ["MovieDetailView", "SeriesDetailView"]


async def test_playing_an_episode_records_its_series_for_continue_watching(
    stores: tuple[ProgressStore, Recents, Catalogue],
    client: XtreamClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    progress = stores[0]
    played: list[dict[str, Any]] = []

    async def start(self: Any) -> None:
        await self.on_play(
            "Demo Show: 1. One", "http://x.invalid/e", key=episode_key(11), start=0.0
        )

    monkeypatch.setattr(SeriesDetailView, "start", start)
    await _app(client, progress, played).open_title(SHOW)
    assert played[0]["key"] == episode_key(11)
    await progress.save(episode_key(11), 100, 3000)
    assert await progress.series_of([episode_key(11)]) == {episode_key(11): 7}


async def test_resume_without_saved_progress_starts_the_film_from_the_beginning(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    from iptv_app.detail import MovieDetail

    played: list[dict[str, Any]] = []

    async def on_play(title: str, url: str, **kw: Any) -> None:
        played.append(kw)

    view = MovieDetailView(MovieDetail(client, FILM), on_play, _noop, stores[0])
    await view.refresh_progress()
    await view.resume()
    assert played == [{"key": movie_key(1), "start": 0.0}]


async def test_only_started_and_unfinished_titles_are_listed(
    stores: tuple[ProgressStore, Recents, Catalogue], client: XtreamClient
) -> None:
    progress, recents, cat = stores
    browser = VodBrowser(cat, client, "movie", recents=recents, progress=progress)
    for film in (FILM, OTHER_FILM, Movie(stream_id=3, name="Third")):
        await recents.record_title(film)
    await progress.save(movie_key(1), 10, 6000)  # under 30 s: not started
    await progress.save(movie_key(2), 5000, 6000)  # 83%: still going
    await progress.save(movie_key(3), 5800, 6000)  # past 95%: finished
    await browser.open_category(CONTINUE)
    assert [m.stream_id for m in browser.items if isinstance(m, Movie)] == [2]


async def test_clearing_progress_and_pruning_remove_series_links(tmp_path: Path) -> None:
    store = ProgressStore(tmp_path / "p.sqlite3", max_entries=1)
    await store.save(episode_key(1), 100, 3000)
    await store.link_series(episode_key(1), 7)
    await store.save(episode_key(2), 100, 3000)  # pushes episode 1 out
    await store.link_series(episode_key(2), 7)
    assert await store.series_of([episode_key(1), episode_key(2)]) == {episode_key(2): 7}
    await store.clear(episode_key(2))
    assert await store.series_of([episode_key(2)]) == {}
    assert await store.series_of([]) == {}
    store.close()
