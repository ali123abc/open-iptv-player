"""Football detection: guide and name candidates, and the live check's one-stream rule."""

from __future__ import annotations

import httpx
import pytest
import respx

from iptv_core import football
from iptv_core.epg import Programme
from iptv_core.football import (
    Candidate,
    LiveChecker,
    candidates,
    is_football,
    on_air,
    stream_is_live,
)
from iptv_core.models import LiveChannel

NOW = 1_000_000.0
URL = "http://xtream.example.invalid:8080/live/demo_user/demo_pass/{}.ts"


def ch(i: int, name: str) -> LiveChannel:
    return LiveChannel(stream_id=i, name=name)


def prog(title: str, start: float = NOW - 600, stop: float = NOW + 3000) -> Programme:
    return Programme("x", start, stop, title)


def test_two_football_one_film_gives_two_candidates() -> None:
    a, b, c = ch(1, "Demo Sport 1"), ch(2, "Demo Sport 2"), ch(3, "Demo Movies")
    found = candidates(
        [a, b, c],
        {
            a.name: prog("Football: Demo United v Demo City"),
            b.name: prog("Premier League: Demo Rovers v Demo Town"),
            c.name: prog("Demo Film"),
        },
        NOW,
    )
    assert [x.channel for x in found] == [a, b]
    assert {x.source for x in found} == {"guide"}


@pytest.mark.parametrize(
    "title",
    [
        "Football Highlights",
        "Premier League Replay",
        "Match of the Day Football Show",
        "Champions League Classic: 2005 final",
        "Football Focus Preview",
        "Soccer Saturday Talk",
        "La Liga Full Match",
        "Bundesliga Review",
    ],
)
def test_replays_and_talk_are_not_live(title: str) -> None:
    assert not is_football(title)


def test_live_titles_pass() -> None:
    assert is_football("Live Football: Demo United v Demo City")
    assert is_football("UEFA Champions League: Demo FC v Sample FC")


def test_guide_overrules_the_name() -> None:
    sport = ch(1, "Premier League 1")
    assert candidates([sport], {sport.name: prog("Demo Film")}, NOW) == []


def test_name_is_the_fallback_when_the_guide_has_nothing() -> None:
    named, plain = ch(1, "Premier League 1"), ch(2, "Demo News")
    found = candidates([named, plain], {}, NOW)
    assert found == [Candidate(named, "name")]
    # an ended programme counts as nothing
    old = {named.name: prog("x", NOW - 5000, NOW - 100)}
    assert candidates([named], old, NOW)[0].source == "name"


def test_guide_candidates_come_first() -> None:
    named, guided = ch(1, "Premier League 1"), ch(2, "Demo Sport")
    found = candidates([named, guided], {guided.name: prog("Football: A v B")}, NOW)
    assert [x.channel for x in found] == [guided, named]


def cands(*ids: int) -> list[Candidate]:
    return [Candidate(ch(i, f"C{i}"), "guide") for i in ids]


class Probe:
    def __init__(self, live: set[int]) -> None:
        self.live, self.opened = live, []

    async def __call__(self, url: str) -> bool:
        n = int(url.rsplit("/", 1)[1].split(".")[0])
        self.opened.append(n)
        return n in self.live


def checker(probe: Probe, idle=lambda: True, **kw) -> LiveChecker:  # type: ignore[no-untyped-def]
    return LiveChecker(probe, idle, lambda c: URL.format(c.stream_id), **kw)


async def test_failed_test_is_not_listed() -> None:
    result = await checker(Probe({1})).check(cands(1, 2))
    assert [c.stream_id for c in result.live] == [1]


async def test_no_test_runs_while_something_plays() -> None:
    probe = Probe({1})
    result = await checker(probe, idle=lambda: False).check(cands(1, 2))
    assert probe.opened == [] and result.live == [] and result.busy


async def test_stops_when_playback_starts_midway() -> None:
    state = {"idle": True}
    probe = Probe({1, 2, 3})

    async def starting(url: str) -> bool:
        state["idle"] = False  # the person pressed play during the first test
        return await probe(url)

    result = await checker(starting, idle=lambda: state["idle"]).check(cands(1, 2, 3))  # type: ignore[arg-type]
    assert probe.opened == [1] and result.busy


async def test_cap_and_cache() -> None:
    now = [0.0]
    probe = Probe({1, 2, 3})
    c = checker(probe, clock=lambda: now[0], cap=2, ttl=300)
    first = await c.check(cands(1, 2, 3))
    assert probe.opened == [1, 2] and first.unchecked == 1
    again = await c.check(cands(1, 2, 3))  # 1 and 2 remembered, so 3 gets the free slot
    assert probe.opened == [1, 2, 3] and len(again.live) == 3
    now[0] = 301.0
    await c.check(cands(1))
    assert probe.opened == [1, 2, 3, 1]


async def test_found_channels_are_reported_as_they_arrive() -> None:
    seen: list[int] = []
    await checker(Probe({2})).check(cands(1, 2), lambda c: seen.append(c.stream_id))
    assert seen == [2]


async def test_probe_reads_data_and_rejects_errors() -> None:
    async with httpx.AsyncClient() as http:
        with respx.mock:
            respx.get(URL.format(1)).respond(content=b"\x47" * 5000)
            respx.get(URL.format(2)).respond(404)
            respx.get(URL.format(3)).respond(
                200, content=b"<html>", headers={"content-type": "text/html"}
            )
            respx.get(URL.format(4)).respond(content=b"")
            respx.get(URL.format(5)).mock(side_effect=httpx.ConnectError("nope"))
            assert await stream_is_live(http, URL.format(1))
            assert not await stream_is_live(http, URL.format(2))
            assert not await stream_is_live(http, URL.format(3))
            assert not await stream_is_live(http, URL.format(4))
            assert not await stream_is_live(http, URL.format(5))


async def test_empty_body_is_retried_once() -> None:
    async with httpx.AsyncClient() as http, respx.mock:
        route = respx.get(URL.format(1)).mock(
            side_effect=[httpx.Response(200, content=b""), httpx.Response(200, content=b"x" * 5000)]
        )
        assert await stream_is_live(http, URL.format(1))
        assert route.call_count == 2


def test_on_air_start_is_inclusive_and_stop_exclusive() -> None:
    p = prog("x", 100.0, 200.0)
    assert on_air(p, 100.0) and not on_air(p, 200.0) and not on_air(None, 100.0)


async def test_probe_rejects_json_errors_and_server_trouble_and_slow_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(football, "PROBE_TIMEOUT", 0.05)
    async with httpx.AsyncClient() as http, respx.mock:
        respx.get(URL.format(1)).respond(
            200, content=b"{}", headers={"content-type": "application/json"}
        )
        respx.get(URL.format(2)).respond(403)
        respx.get(URL.format(3)).respond(503)
        respx.get(URL.format(4)).mock(side_effect=httpx.ReadTimeout("slow"))
        for n in (1, 2, 3, 4):
            assert not await stream_is_live(http, URL.format(n))
