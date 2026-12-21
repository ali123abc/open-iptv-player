from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from iptv_core import Credentials
from iptv_core.progress import ProgressStore, default_path, episode_key, movie_key


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        self.now += 1
        return self.now


@pytest.fixture
def store(tmp_path: Path) -> Iterator[ProgressStore]:
    s = ProgressStore(tmp_path / "progress.sqlite3", clock=Clock(), max_entries=3)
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


async def test_past_95_percent_clears(store: ProgressStore) -> None:
    await store.save("episode:9", 1000, 2700)
    await store.save("episode:9", 2600, 2700)
    assert await store.get("episode:9") is None


async def test_unknown_duration_is_kept(store: ProgressStore) -> None:
    await store.save("movie:2", 120, 0)
    p = await store.get("movie:2")
    assert p is not None and p.fraction == 0.0


async def test_update_moves_item_to_front(store: ProgressStore) -> None:
    await store.save("movie:1", 100, 1000)
    await store.save("movie:2", 100, 1000)
    await store.save("movie:1", 200, 1000)
    assert [p.key for p in await store.recent()] == ["movie:1", "movie:2"]
    assert [p.key for p in await store.recent(limit=1)] == ["movie:1"]


async def test_oldest_entries_are_dropped_past_the_cap(store: ProgressStore) -> None:
    for i in range(5):
        await store.save(f"movie:{i}", 100, 1000)
    assert [p.key for p in await store.recent()] == ["movie:4", "movie:3", "movie:2"]


async def test_clear(store: ProgressStore) -> None:
    await store.save("movie:1", 100, 1000)
    await store.clear("movie:1")
    assert await store.recent() == []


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
        server_url="http://xtream.example.invalid", username="other_user", password="demo_pass"
    )
    path = default_path(a)
    assert path.parent == tmp_path and path != default_path(b)
    assert "demo_user" not in path.name and "example" not in path.name
    assert default_path().name == "progress.sqlite3"
