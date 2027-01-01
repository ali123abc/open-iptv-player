from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from iptv_app.guide_service import Guide, NowNext, guide_line, show_now_next
from iptv_core.epg import Programme
from iptv_core.guide import GUIDE_TTL, GuideStore

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
URL = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
T18 = datetime(2026, 12, 21, 18, tzinfo=UTC).timestamp()


class Clock:
    now = T18 + 1800

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> Iterator[GuideStore]:
    s = GuideStore(tmp_path / "guide.sqlite3", clock=clock)
    yield s
    s.close()


async def test_refresh_when_stale_then_lookup(store: GuideStore, clock: Clock) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        route = respx.get(URL).respond(content=GUIDE)
        assert await guide.refresh_if_stale() is True
        assert await guide.refresh_if_stale() is False  # fresh: no second download
        clock.now += GUIDE_TTL.total_seconds()
        assert await guide.refresh_if_stale() is True
        clock.now = T18 + 1800
        assert await guide.refresh_if_stale(force=True) is True
    assert route.call_count == 3
    found = await guide.lookup(["UK | Demo News HD", "Unknown", "UK | Demo News HD"])
    assert list(found) == ["UK | Demo News HD"]
    news = found["UK | Demo News HD"]
    assert news.now is not None and news.now.title == "Evening Demo Bulletin"
    assert news.next is not None and news.next.title == "Demo Weather"
    assert news.progress(T18 + 1800) == pytest.approx(0.5)


async def test_failures_are_logged_redacted_and_swallowed(
    store: GuideStore, caplog: pytest.LogCaptureFixture
) -> None:
    guide = Guide(store, URL)
    with respx.mock, caplog.at_level(logging.WARNING):
        respx.get(URL).mock(side_effect=httpx.ConnectError(f"cannot reach {URL}"))
        assert await guide.refresh_if_stale() is False
        respx.get(URL).respond(content=b"<tv><programme")
        assert await guide.refresh_if_stale() is False
    assert "Guide update failed" in caplog.text
    assert "demo_pass" not in caplog.text and "demo_user" not in caplog.text
    assert await guide.lookup(["Demo News"]) == {}  # nothing stored: no guide


async def test_no_source_means_no_guide(store: GuideStore) -> None:
    guide = Guide(store, None)
    assert not guide.enabled
    assert await guide.refresh_if_stale(force=True) is False
    assert await guide.lookup(["Demo News"]) == {}


async def test_lookup_survives_a_closed_store(store: GuideStore) -> None:
    store.close()
    assert await Guide(store, URL).lookup(["Demo News"]) == {}


def test_progress_edges() -> None:
    show = Programme("demo-news", 100.0, 200.0, "Demo")
    assert NowNext(show, None).progress(50) == 0.0
    assert NowNext(show, None).progress(250) == 1.0
    assert NowNext(None, show).progress(150) == 0.0
    assert NowNext(Programme("x", 5.0, 5.0, "Zero"), None).progress(5) == 0.0


async def test_unexpected_errors_log_only_their_type(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(GuideStore):
        def is_stale(self, ttl: object = None, url: object = None) -> bool:
            raise RuntimeError(f"boom {URL}")

    broken = Broken(tmp_path / "broken.sqlite3")
    try:
        with caplog.at_level(logging.WARNING):
            assert await Guide(broken, URL).refresh_if_stale() is False
        assert "Guide update failed: RuntimeError" in caplog.text
        assert "demo_pass" not in caplog.text
    finally:
        broken.close()


def test_guide_line_for_the_player() -> None:
    now = Programme("demo-news", T18, T18 + 3600, "Evening Demo Bulletin")
    nxt = Programme("demo-news", T18 + 3600, T18 + 5400, "Demo Weather")
    at = time.strftime("%H:%M", time.localtime(T18 + 3600))
    assert (
        guide_line(NowNext(now, nxt)) == f"Now: Evening Demo Bulletin  ·  Next {at}: Demo Weather"
    )
    assert guide_line(NowNext(None, nxt)) == f"Next {at}: Demo Weather"
    assert guide_line(NowNext(now, None)) == "Now: Evening Demo Bulletin"
    assert guide_line(None) == ""
    assert guide_line(NowNext(None, None)) == ""


def test_player_shows_and_hides_the_guide_line() -> None:
    from iptv_app.views.player import PlayerView

    async def back() -> None:
        return None

    player = PlayerView("Demo News", "http://xtream.example.invalid/live/x.ts", back)
    assert not any(g.visible for g in player.guides)
    player.show_guide("Now: Demo")  # off-screen: must not raise
    assert [(g.visible, g.value) for g in player.guides] == [(True, "Now: Demo")] * 2
    player.show_guide("")
    assert not any(g.visible for g in player.guides)


async def test_line_goes_only_to_the_player_still_showing(store: GuideStore) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await store.refresh(URL)
    guide = Guide(store, URL)
    shown: list[str] = []
    await show_now_next(guide, "UK | Demo News HD", lambda: True, shown.append)
    assert shown == [
        "Now: Evening Demo Bulletin  ·  Next "
        + time.strftime("%H:%M", time.localtime(T18 + 3600))
        + ": Demo Weather"
    ]
    await show_now_next(guide, "UK | Demo News HD", lambda: False, shown.append)
    assert len(shown) == 1  # the user moved on: the old channel's line is dropped
    await show_now_next(Guide(store, None), "UK | Demo News HD", lambda: True, shown.append)
    assert shown[-1] == ""  # no guide: the line stays hidden


async def test_the_accounts_own_guide_is_used_when_no_address_is_typed(
    store: GuideStore, caplog: pytest.LogCaptureFixture
) -> None:
    own = "https://guide.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
    guide = Guide(store, None, default_url=own)
    assert guide.enabled and guide.url == own and guide.custom_url is None
    with respx.mock, caplog.at_level(logging.WARNING):
        route = respx.get(own).respond(content=GUIDE)
        assert await guide.refresh_if_stale() is True
        assert route.call_count == 1
        guide.custom_url = "https://other.example.invalid/guide.xml"  # a typed address wins
        assert guide.url == guide.custom_url
        guide.custom_url = None
        respx.get(own).mock(side_effect=httpx.ConnectError(f"cannot reach {own}"))
        assert await guide.refresh_if_stale(force=True) is False
    assert "demo_pass" not in caplog.text and "demo_user" not in caplog.text


async def test_the_providers_guide_id_reaches_every_lookup(store: GuideStore) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await guide.refresh_if_stale()
    odd = "XX: Completely other name"
    assert await guide.lookup([odd]) == {}
    found = await guide.lookup([odd], {odd: "demo-news"})
    now = found[odd].now
    assert now is not None and now.title == "Evening Demo Bulletin"
    window = await guide.window([odd], T18, T18 + 3600, {odd: "demo-news"})
    assert [p.title for p in window[odd]] == ["Evening Demo Bulletin"]
    shown: list[str] = []
    await show_now_next(guide, odd, lambda: True, shown.append, "demo-news")
    assert shown and "Evening Demo Bulletin" in shown[0]


OTHER = "https://other.example.invalid/xmltv.php?username=demo_user&password=demo_pass"


async def test_a_failing_source_is_not_asked_again_for_six_hours(
    store: GuideStore, clock: Clock
) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        route = respx.get(URL).respond(status_code=500)
        assert await guide.refresh_if_stale() is False  # fails, and is remembered
        assert route.call_count == 1
        assert await guide.refresh_if_stale() is False  # the next launch does not retry
        assert route.call_count == 1
        assert await guide.refresh_if_stale(force=True) is False  # manual refresh still asks
        assert route.call_count == 2
        clock.now += 6 * 3600 + 1
        route.respond(content=GUIDE)
        assert await guide.refresh_if_stale() is True  # after the wait it tries again
        assert route.call_count == 3
        assert not store.recently_failed(URL)  # success clears the memory of the failure


async def test_a_different_address_is_not_held_back_by_an_earlier_failure(
    store: GuideStore,
) -> None:
    with respx.mock:
        respx.get(URL).respond(status_code=500)
        respx.get(OTHER).respond(content=GUIDE)
        assert await Guide(store, URL).refresh_if_stale() is False
        assert await Guide(store, OTHER).refresh_if_stale() is True  # not the failed source


async def test_another_source_is_never_shown_the_old_guide(store: GuideStore) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        respx.get(OTHER).respond(status_code=500)
        first = Guide(store, URL)
        assert await first.refresh_if_stale() is True
        assert await first.lookup(["UK | Demo News HD"])  # its own guide shows
        second = Guide(store, OTHER)  # another account or address, six hours not yet up
        assert store.is_stale(url=OTHER) and not store.is_stale(url=URL)
        assert await second.lookup(["UK | Demo News HD"]) == {}
        assert await second.window(["UK | Demo News HD"], 0, 2e9) == {}
        assert await second.refresh_if_stale() is False  # download failed: still nothing shown
        assert await second.lookup(["UK | Demo News HD"]) == {}


async def test_a_guide_stored_before_sources_were_recorded_is_kept(
    store: GuideStore,
) -> None:
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await Guide(store, URL).refresh_if_stale()
    store._db.execute("DELETE FROM state WHERE key = 'source'")
    assert store.matches_source(OTHER) and not store.is_stale(url=OTHER)


async def test_the_address_is_never_written_to_the_guide_file(
    store: GuideStore, tmp_path: Path
) -> None:
    with respx.mock:
        respx.get(URL).respond(status_code=500)
        await Guide(store, URL).refresh_if_stale()
        respx.get(OTHER).respond(content=GUIDE)
        await Guide(store, OTHER).refresh_if_stale()
    store.close()
    raw = (tmp_path / "guide.sqlite3").read_bytes()
    assert b"demo_pass" not in raw and b"demo_user" not in raw and b"example.invalid" not in raw


async def test_a_changed_password_is_the_same_source_and_nothing_secret_is_hashed(
    store: GuideStore,
) -> None:
    changed = URL.replace("demo_pass", "demo_pass_changed")
    other_user = URL.replace("username=demo_user", "username=demo_other")
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await Guide(store, URL).refresh_if_stale()
    assert store.matches_source(changed)  # same host, path and user: same guide
    assert not store.matches_source(other_user)  # another account is another source
    raw = store._run("SELECT key, value FROM state", ())
    stored = " ".join(f"{k}={v}" for k, v in raw)
    assert "demo_pass" not in stored


async def test_failure_backoff_edges_and_a_db_error_is_ignored(
    store: GuideStore, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        respx.get(URL).respond(status_code=500)
        await guide.refresh_if_stale()
    clock.now += 6 * 3600 - 1
    assert store.recently_failed(URL)  # still inside the six hours
    clock.now += 2
    assert not store.recently_failed(URL)
    monkeypatch.setattr(store, "_fingerprint", lambda _: (_ for _ in ()).throw(sqlite3.Error()))
    store._note_failure(URL)  # a courtesy: never raises


async def test_empty_and_unreachable_guides_count_as_failures_too(
    store: GuideStore,
) -> None:
    guide = Guide(store, URL)
    with respx.mock:
        respx.get(URL).mock(side_effect=httpx.ConnectError("no route"))
        assert await guide.refresh_if_stale() is False
    assert store.recently_failed(URL)


async def test_window_of_is_keyed_by_the_callers_key_and_never_raises(
    store: GuideStore, caplog: pytest.LogCaptureFixture
) -> None:
    assert await Guide(store, "").window_of([(1, "Demo News", None)], T18, T18 + 3600) == {}
    guide = Guide(store, URL)
    with respx.mock:
        respx.get(URL).respond(content=GUIDE)
        await guide.refresh_if_stale()
    got = await guide.window_of(
        [(5, "Same name", "demo-news"), (6, "Same name", "demo-sport")], T18, T18 + 4 * 3600
    )
    assert set(got) == {5, 6} and got[5][0].title != got[6][0].title
    other = Guide(store, "https://other.example.invalid/xmltv.php")  # another address
    assert await other.window_of([(5, "x", "demo-news")], T18, T18 + 3600) == {}

    def broken(*_: object) -> dict[int | str, list[Programme]]:
        raise sqlite3.OperationalError(URL)

    store.window_of = broken  # type: ignore[method-assign]
    with caplog.at_level(logging.WARNING):
        assert await guide.window_of([(5, "x", None)], T18, T18 + 3600) == {}
    assert "demo_pass" not in caplog.text and "OperationalError" in caplog.text
