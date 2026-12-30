"""The Downloads screen and the Download buttons, off-screen."""

from __future__ import annotations

from typing import Any, cast

import flet as ft

from conftest import load
from iptv_app.detail import MovieDetail
from iptv_app.views.detail import MovieDetailView
from iptv_app.views.downloads import EMPTY, DownloadsView, format_size, status_line
from iptv_core import XtreamClient
from iptv_core.downloads import Download
from iptv_core.models import Movie


def item(status: str, done: int = 0, total: int = 0, error: str | None = None) -> Download:
    return Download("movie:1", "movie", 1, "mp4", "Demo Film", status, done, total, None, error)  # type: ignore[arg-type]


def test_sizes_and_status_lines() -> None:
    assert format_size(900) == "900 B" and format_size(1536) == "2 KB"
    assert format_size(1_610_612_736) == "1.5 GB"
    assert status_line(item("queued")) == "Waiting"
    assert status_line(item("downloading", 50 * 1024**2, 200 * 1024**2)) == (
        "Downloading · 50.0 MB of 200.0 MB"
    )
    assert status_line(item("done", 1024**3, 1024**3)) == "Saved · 1.0 GB"
    assert status_line(item("failed", error="Not enough free disk space.")).startswith("Not enough")


async def test_view_lists_plays_removes_and_retries() -> None:
    rows = [item("done", 100, 100)]
    calls: list[tuple[str, str]] = []

    async def load() -> list[Download]:
        return list(rows)

    async def play(d: Download) -> None:
        calls.append(("play", d.key))

    async def remove(key: str) -> None:
        calls.append(("remove", key))
        rows.clear()

    async def retry(key: str) -> None:
        calls.append(("retry", key))

    view = DownloadsView(load, play, remove, retry)
    await view.start()
    assert view.empty.visible is False and len(view.items.controls) == 1
    tile = cast(ft.ListTile, view.items.controls[0])
    await cast(Any, tile.on_click)(None)
    delete = cast(ft.Row, tile.trailing).controls[-1]
    await cast(Any, delete.on_click)(None)
    assert calls == [("play", "movie:1"), ("remove", "movie:1")]
    assert view.empty.visible is True and view.empty.value == EMPTY

    rows.append(item("failed", error="x"))
    await view.refresh()
    buttons = cast(ft.Row, cast(ft.ListTile, view.items.controls[0]).trailing).controls
    await cast(Any, buttons[0].on_click)(None)
    assert calls[-1] == ("retry", "movie:1")


async def test_unfinished_item_is_not_played() -> None:
    played: list[str] = []

    async def load() -> list[Download]:
        return [item("downloading", 5, 10)]

    async def play(d: Download) -> None:
        played.append(d.key)

    async def noop(_: str) -> None: ...

    view = DownloadsView(load, play, noop, noop)
    await view.start()
    await cast(Any, cast(ft.ListTile, view.items.controls[0]).on_click)(None)
    assert played == []


async def test_movie_download_button(client: XtreamClient) -> None:
    asked: list[bool] = []

    async def nothing(*a: Any, **k: Any) -> None: ...

    async def download() -> None:
        asked.append(True)

    detail = MovieDetail(client, Movie(stream_id=501, name="Demo Film", container_extension="mkv"))
    view = MovieDetailView(detail, nothing, nothing, None, download)
    assert view.download_button.visible is True
    await view._download(cast(Any, None))
    assert asked == [True] and view.download_button.disabled is True
    assert detail.extension == "mkv"

    assert MovieDetailView(detail, nothing, nothing).download_button.visible is False


async def test_series_download_season_and_all(client: XtreamClient, api: Any) -> None:
    from iptv_app.detail import SeriesDetail
    from iptv_app.views.detail import SeriesDetailView
    from iptv_core.models import Series

    api.get("/player_api.php").respond(json=load("series_info"))
    got: list[list[int]] = []

    async def many(episodes: list[Any]) -> None:
        got.append([e.id for e in episodes])

    async def nothing(*a: Any, **k: Any) -> None: ...

    view = SeriesDetailView(
        SeriesDetail(client, Series(series_id=701, name="Demo")), nothing, nothing, None, None, many
    )
    await view.start()
    season = [e.id for e in view.detail.episodes]
    everything = [e.id for e in view._all_episodes()]
    assert view.download_season.visible and view.download_season.content == (
        f"Download season ({len(season)})"
    )
    assert len(everything) > len(season)
    assert view.download_all.visible and view.download_all.content == (
        f"Download all ({len(everything)})"
    )
    await view._download_season(cast(Any, None))
    await view._download_all(cast(Any, None))
    assert got == [season, everything]

    plain = SeriesDetailView(
        SeriesDetail(client, Series(series_id=701, name="Demo")), nothing, nothing
    )
    await plain.start()
    assert plain.download_season.visible is False
