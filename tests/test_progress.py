from __future__ import annotations

import itertools
from collections.abc import Iterator
from pathlib import Path

import pytest

from iptv_core import Credentials
from iptv_core.progress import (
    MAX_ENTRIES,
    ProgressStore,
    default_path,
    episode_key,
    movie_key,
)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[ProgressStore]:
    s = ProgressStore(
        tmp_path / "progress.sqlite3", clock=itertools.count(1001).__next__, max_entries=3
    )
    yield s
    s.close()


async def test_save_and_get(store: ProgressStore) -> None:
    await store.save(movie_key(501), 600, 6000)
    p = await store.get("movie:501")
    assert p is not None and (p.position, p.duration) == (600, 6000)
    assert p.fraction == pytest.approx(0.1)
    assert await store.get(episode_key(9001)) is None


async def test_under_30_seconds_is_ignored(store: ProgressStore) -> None:
    await store.save("movie:1", 29.9, 6000)
    assert await store.get("movie:1") is None


async def test_under_30_seconds_keeps_earlier_position(store: ProgressStore) -> None:
    await store.save("movie:1", 300, 6000)
    await store.save("movie:1", 5, 6000)  # restarted from the top, not yet worth saving
    p = await store.get("movie:1")
    assert p is not None and p.position == 300


async def test_unknown_duration_is_kept(store: ProgressStore) -> None:
    await store.save("movie:2", 120, 0)
    await store.save("movie:3", 120, -5)  # negative is stored as unknown
    for key in ("movie:2", "movie:3"):
        p = await store.get(key)
        assert p is not None and p.duration == 0 and p.fraction == 0.0


async def test_update_moves_item_to_front(store: ProgressStore) -> None:
    await store.save("movie:1", 100, 1000)
    await store.save("movie:2", 100, 1000)
    await store.save("movie:1", 200, 1000)
    assert [p.key for p in await store.recent()] == ["movie:1", "movie:2"]
    assert [p.key for p in await store.recent(limit=1)] == ["movie:1"]
    await store.clear("movie:1")
    assert [p.key for p in await store.recent()] == ["movie:2"]


async def test_oldest_entries_are_dropped_past_the_cap(store: ProgressStore) -> None:
    for i in range(5):
        await store.save(f"movie:{i}", 100, 1000)
    assert [p.key for p in await store.recent()] == ["movie:4", "movie:3", "movie:2"]


async def test_progress_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "p.sqlite3"
    first = ProgressStore(path)
    await first.save("movie:1", 100, 1000)
    first.close()
    second = ProgressStore(path)
    assert await second.get("movie:1") is not None
    second.close()


def test_default_path_hides_account_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("iptv_core.progress.user_data_path", lambda *a, **k: tmp_path)
    a = Credentials(
        server_url="http://xtream.example.invalid", username="demo_user", password="demo_pass"
    )
    b = Credentials(
        server_url="http://xtream.example.invalid", username="demo_user_2", password="demo_pass"
    )
    path = default_path(a)
    assert path.parent == tmp_path and path != default_path(b)
    assert "demo_user" not in path.name and "example" not in path.name
    assert default_path().name == "progress.sqlite3"


async def test_rule_boundaries(store: ProgressStore) -> None:
    await store.save("movie:1", 30.0, 6000)
    assert await store.get("movie:1") is not None  # exactly 30 s is stored
    await store.save("movie:2", 950, 1000)
    assert await store.get("movie:2") is not None  # exactly 95% is kept
    await store.save("movie:2", 951, 1000)
    assert await store.get("movie:2") is None
    assert MAX_ENTRIES == 400


@pytest.mark.parametrize(
    ("position", "duration"), [(float("nan"), 1000), (100, float("nan")), (float("inf"), 0)]
)
async def test_non_finite_values_are_ignored(
    store: ProgressStore, position: float, duration: float
) -> None:
    await store.save("movie:1", position, duration)
    assert await store.recent() == []


async def test_mark_watched_clears_the_resume_point_and_ticks(store: ProgressStore) -> None:
    await store.save(movie_key(1), 600, 6000)
    await store.link_series(episode_key(9), 701)
    await store.mark_watched(movie_key(1))
    assert await store.get(movie_key(1)) is None  # off Continue Watching
    assert await store.is_watched(movie_key(1))
    assert not await store.is_watched(movie_key(2))
    await store.mark_watched(movie_key(1))  # twice is fine
    await store.save(episode_key(9), 600, 2700)
    await store.link_series(episode_key(9), 701)
    await store.mark_watched(episode_key(9))
    assert await store.series_of([episode_key(9)]) == {}  # no longer a series to continue
    assert await store.watched_among([movie_key(1), movie_key(2), episode_key(9)]) == {
        movie_key(1),
        episode_key(9),
    }


async def test_mark_unwatched_forgets_everything(store: ProgressStore) -> None:
    await store.save(movie_key(1), 600, 6000)
    await store.mark_watched(movie_key(1))
    await store.mark_unwatched(movie_key(1))
    assert not await store.is_watched(movie_key(1))
    assert await store.get(movie_key(1)) is None
    await store.save(movie_key(2), 600, 6000)
    await store.mark_unwatched(movie_key(2))  # also takes off a half-watched resume point
    assert await store.get(movie_key(2)) is None


async def test_finishing_ticks_and_starting_again_removes_the_tick(
    store: ProgressStore,
) -> None:
    await store.save(movie_key(1), 5900, 6000)  # past 95%
    assert await store.get(movie_key(1)) is None and await store.is_watched(movie_key(1))
    await store.save(movie_key(1), 20, 6000)  # under 30 s: just a glance, still watched
    assert await store.is_watched(movie_key(1))
    await store.save(movie_key(1), 600, 6000)  # watching it again
    assert not await store.is_watched(movie_key(1))
    assert await store.get(movie_key(1)) is not None


async def test_watched_among_handles_empty_and_long_lists(store: ProgressStore) -> None:
    assert await store.watched_among([]) == set()
    keys = [episode_key(i) for i in range(1200)]  # more than one batch of variables
    await store.mark_watched(keys[-1])
    assert await store.watched_among(keys) == {keys[-1]}
