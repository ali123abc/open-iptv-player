from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from iptv_core import Credentials
from iptv_core.favourites import Favourites, default_path
from iptv_core.models import LiveChannel, Movie, Series

NEWS = LiveChannel(stream_id=101, name="Demo News HD", category_id="1")
SPORT = LiveChannel(stream_id=102, name="Demo Sport 4K", category_id="2")
FILM = Movie(stream_id=501, name="Demo Film (2024)", container_extension="mkv")
SHOW = Series(series_id=701, name="Demo Drama Series")


class Clock:
    now = 1_000.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


@pytest.fixture
def favs(tmp_path: Path) -> Iterator[Favourites]:
    f = Favourites(tmp_path / "library.sqlite3", clock=Clock())
    yield f
    f.close()


async def test_add_list_newest_first_and_remove(favs: Favourites) -> None:
    await favs.add(NEWS)
    await favs.add(SPORT)
    await favs.add(FILM)
    assert await favs.items("live") == [SPORT, NEWS]
    assert await favs.items("movie") == [FILM]  # round-trips every field
    assert await favs.ids("live") == {101, 102}
    await favs.remove("live", 101)
    assert await favs.ids("live") == {102}
    await favs.remove("live", 999)  # removing a missing one is fine


async def test_toggle_and_kinds_are_separate(favs: Favourites) -> None:
    assert await favs.toggle(SHOW) is True
    assert await favs.items("series") == [SHOW]
    assert await favs.items("live") == []
    assert await favs.toggle(SHOW) is False
    assert await favs.items("series") == []


async def test_adding_twice_keeps_one(favs: Favourites) -> None:
    await favs.add(NEWS)
    await favs.add(NEWS)
    assert await favs.items("live") == [NEWS]


async def test_survives_reopen(tmp_path: Path) -> None:
    first = Favourites(tmp_path / "lib.sqlite3")
    await first.add(FILM)
    first.close()
    second = Favourites(tmp_path / "lib.sqlite3")
    assert await second.items("movie") == [FILM]
    second.close()


def test_default_path_is_per_account_and_hashed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, creds: Credentials
) -> None:
    monkeypatch.setattr("iptv_core.favourites.user_data_path", lambda *a, **k: tmp_path)
    other = Credentials(creds.server_url, "someone_else", "demo_pass")
    assert default_path(creds) != default_path(other)
    assert "demo_user" not in default_path(creds).name


async def test_same_id_in_two_kinds_is_kept_apart(favs: Favourites) -> None:
    channel = LiveChannel(stream_id=501, name="Demo Channel 501")
    await favs.add(channel)
    await favs.add(FILM)
    await favs.remove("live", 501)
    assert await favs.items("live") == []
    assert await favs.items("movie") == [FILM]


async def test_adding_again_replaces_and_moves_to_top(favs: Favourites) -> None:
    renamed = NEWS.model_copy(update={"name": "Demo News"})
    for item in (NEWS, SPORT, renamed):
        await favs.add(item)
    assert await favs.items("live") == [renamed, SPORT]


async def test_unreadable_row_is_skipped(favs: Favourites) -> None:
    await favs.add(NEWS)
    await favs._write(
        "INSERT INTO favourites VALUES (?, ?, ?, ?)", ("live", 999, '{"name": 1}', 0.0)
    )
    assert await favs.items("live") == [NEWS]


async def test_quirky_provider_item_round_trips(favs: Favourites) -> None:
    raw = {"stream_id": "501", "name": "Demo Film", "rating": "", "added": None, "x": 1}
    film = Movie.model_validate(raw)
    await favs.add(film)
    assert await favs.items("movie") == [film]
