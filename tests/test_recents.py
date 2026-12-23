from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from iptv_core import recents as recents_module
from iptv_core.favourites import Favourites
from iptv_core.models import LiveChannel, Movie, Series
from iptv_core.recents import Recents


class Clock:
    now = 1_000.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


def ch(n: int) -> LiveChannel:
    return LiveChannel(stream_id=n, name=f"Demo Channel {n}")


@pytest.fixture
def recents(tmp_path: Path) -> Iterator[Recents]:
    r = Recents(tmp_path / "library.sqlite3", clock=Clock(), keep=3)
    yield r
    r.close()


async def test_newest_first_and_replay_moves_to_top(recents: Recents) -> None:
    for n in (1, 2, 3):
        await recents.record(ch(n))
    await recents.record(ch(1))
    assert [c.stream_id for c in await recents.channels()] == [1, 3, 2]


async def test_keeps_only_the_newest(recents: Recents) -> None:
    for n in range(1, 7):
        await recents.record(ch(n))
    assert [c.stream_id for c in await recents.channels()] == [6, 5, 4]


async def test_survives_reopen_and_shares_the_library_file(tmp_path: Path) -> None:
    path = tmp_path / "library.sqlite3"
    favs = Favourites(path)
    r = Recents(path)
    await r.record(ch(7))
    await favs.add(ch(8))
    r.close()
    again = Recents(path)
    assert await again.channels() == [ch(7)]
    assert [c.stream_id for c in await favs.items("live")] == [8]
    again.close()
    favs.close()


async def test_unreadable_row_is_skipped(recents: Recents) -> None:
    await recents.record(ch(1))

    def bad() -> None:
        with recents._db:
            recents._db.execute("INSERT INTO recent_live VALUES (9, '{}', 2000)")

    bad()
    assert await recents.channels() == [ch(1)]


def test_issue_limit_is_thirty() -> None:
    assert recents_module.KEEP == 30


async def test_movies_and_series_are_kept_apart_newest_first(recents: Recents) -> None:
    for n in (1, 2, 3, 4):
        await recents.record_title(Movie(stream_id=n, name=f"Demo Movie {n}"))
    await recents.record_title(Series(series_id=1, name="Demo Show"))
    await recents.record_title(Movie(stream_id=2, name="Demo Movie 2"))
    assert [m.stream_id for m in await recents.titles("movie")] == [2, 4, 3]  # keep=3
    shows = await recents.titles("series")
    assert [s.name for s in shows] == ["Demo Show"]
    assert [c.stream_id for c in await recents.channels()] == []


async def test_unreadable_title_is_skipped(recents: Recents) -> None:
    await recents.record_title(Movie(stream_id=1, name="Demo Movie 1"))
    with recents._lock, recents._db:
        recents._db.execute(
            "INSERT INTO recent_vod (kind, item_id, item, watched_at)"
            " VALUES ('movie', 9, '{bad', 9e9)"
        )
    assert [m.stream_id for m in await recents.titles("movie")] == [1]


async def test_series_note_is_kept_replaced_and_migrated(tmp_path: Path) -> None:
    import sqlite3

    from iptv_app.main import episode_note
    from iptv_core.models import Series

    path = tmp_path / "lib.sqlite3"
    old = sqlite3.connect(path)  # a file from before notes existed
    old.execute(
        "CREATE TABLE recent_vod (kind TEXT NOT NULL, item_id INTEGER NOT NULL,"
        " item TEXT NOT NULL, watched_at REAL NOT NULL, PRIMARY KEY (kind, item_id))"
    )
    old.commit()
    old.close()
    recents = Recents(path)
    show = Series(series_id=7, name="Demo Show")
    await recents.record_title(show, "1. Pilot")
    assert await recents.notes("series") == {7: "1. Pilot"}
    await recents.record_title(show, "2. Second")
    assert await recents.notes("series") == {7: "2. Second"}
    assert [s.name for s in await recents.titles("series")] == ["Demo Show"]
    assert episode_note(show, "Demo Show: 2. Second") == "2. Second"
    assert episode_note(Movie(stream_id=1, name="A: B"), "A: B") is None
    recents.close()


async def test_forget_removes_only_the_chosen_item(recents: Recents) -> None:
    await recents.record(ch(1))
    await recents.record(ch(2))
    await recents.record_title(Movie(stream_id=1, name="Demo Film"))
    await recents.record_title(Series(series_id=1, name="Demo Show"), "2. Two")
    await recents.forget_channel(ch(1))
    await recents.forget_title(Movie(stream_id=1, name="Demo Film"))
    assert [c.stream_id for c in await recents.channels()] == [2]
    assert await recents.titles("movie") == []
    assert [s.name for s in await recents.titles("series")] == ["Demo Show"]  # same id, other kind
    await recents.forget_channel(ch(99))  # not on the list: nothing happens
