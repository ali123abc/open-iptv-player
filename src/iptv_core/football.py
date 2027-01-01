"""Find channels showing a football match right now, then check they are really live.

Two steps. ``candidates`` picks channels that may show a match, from the guide's current
programme, or from the channel name when the guide has nothing for it. ``LiveChecker`` then
opens each candidate's stream briefly to see data arrive. Replays, highlights and talk
shows are left out of the first step: a guide lists those as football too.

The check opens a real stream, and many lines allow one connection (rule 5), so the
checker only runs while ``idle()`` is true and tests one channel at a time. Nothing here
raises on a bad channel (rule 6): a failed test just means "not live".
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

import httpx

from iptv_core.epg import Programme
from iptv_core.models import LiveChannel

log = logging.getLogger(__name__)

CHECK_TTL = 300.0  # seconds a test result is trusted
CHECK_CAP = 12  # most streams opened in one run
PROBE_TIMEOUT = 8.0  # seconds to wait for a stream to send data
PROBE_BYTES = 4096

_WORDS = (
    "football|soccer|premier league|champions league|europa league|conference league|"
    "la liga|laliga|serie a|bundesliga|ligue 1|eredivisie|scottish premiership|"
    "efl|efl championship|sky bet championship|fa cup|carabao cup|copa del rey|world cup|"
    "euro 20\\d\\d|"
    "super cup|nations league"
)
FOOTBALL = re.compile(rf"\b(?:{_WORDS})\b", re.IGNORECASE)
# A programme that is about a match but is not the match: not on air live.
NOT_LIVE = re.compile(
    r"\b(?:replay|replays|highlights?|classic|classics|re-?run|rewind|review|preview|"
    r"magazine|analysis|talk|show|news|round-?up|best of|goals|archive|documentary|"
    r"as it happened|on demand|delayed|recap|story of|legends?|ft\.?|full match)\b"
    r"|\brepeat\b|\bhighlights\b|\b(?:19|20)\d\d[/-]?\d* (?:final|season)\b",
    re.IGNORECASE,
)


def is_football(title: str) -> bool:
    """True when ``title`` names football and does not look like a replay or a talk show."""
    return bool(FOOTBALL.search(title)) and not NOT_LIVE.search(title)


def on_air(programme: Programme | None, at: float) -> bool:
    return programme is not None and programme.start <= at < programme.stop


@dataclass(frozen=True)
class Candidate:
    channel: LiveChannel
    source: Literal["guide", "name"]
    title: str = ""  # the programme that made it a candidate


def candidates(
    channels: Iterable[LiveChannel],
    now: Mapping[str, Programme | None],
    at: float,
) -> list[Candidate]:
    """Channels that may show a football match at ``at``, guide matches first.

    ``now`` maps a channel name to its current programme. A channel with a current
    programme is judged on that alone; one with none is judged on its name.
    """
    by_guide: list[Candidate] = []
    by_name: list[Candidate] = []
    for ch in channels:
        prog = now.get(ch.name)
        if on_air(prog, at):
            assert prog is not None
            text = f"{prog.title} {prog.description or ''}".strip()
            if is_football(prog.title) or (
                FOOTBALL.search(text) and not NOT_LIVE.search(prog.title)
            ):
                by_guide.append(Candidate(ch, "guide", prog.title))
        elif FOOTBALL.search(ch.name) and not NOT_LIVE.search(ch.name):
            by_name.append(Candidate(ch, "name"))
    return by_guide + by_name


async def stream_is_live(http: httpx.AsyncClient, url: str) -> bool:
    """Open ``url``, wait for data, close it. False on any problem; never raises."""
    for _ in range(2):  # an empty body is sent now and then: ask again once
        try:
            async with asyncio.timeout(PROBE_TIMEOUT):
                async with http.stream("GET", url, follow_redirects=True) as resp:
                    if resp.status_code >= 400:
                        return False
                    kind = resp.headers.get("content-type", "").lower()
                    if kind.startswith(("text/html", "application/json")):
                        return False
                    got = 0
                    async for chunk in resp.aiter_bytes():
                        got += len(chunk)
                        if got >= PROBE_BYTES:
                            return True
                    if got:
                        return True
        except (TimeoutError, httpx.HTTPError, httpx.InvalidURL) as exc:
            log.info("Live check failed: %s", type(exc).__name__)  # never the URL
            return False
    return False


@dataclass
class CheckResult:
    live: list[LiveChannel] = field(default_factory=list)
    unchecked: int = 0  # candidates left out by the cap
    busy: bool = False  # stopped because something started playing or downloading


class LiveChecker:
    """Tests candidates one at a time, only while ``idle()``; remembers answers a while."""

    def __init__(
        self,
        probe: Callable[[str], Awaitable[bool]],
        idle: Callable[[], bool],
        url_for: Callable[[LiveChannel], str],
        *,
        clock: Callable[[], float] = time.monotonic,
        ttl: float = CHECK_TTL,
        cap: int = CHECK_CAP,
    ) -> None:
        self._probe, self._idle, self._url_for = probe, idle, url_for
        self._clock, self._ttl, self._cap = clock, ttl, cap
        self._seen: dict[int, tuple[float, bool]] = {}

    async def check(
        self,
        cands: Iterable[Candidate],
        on_live: Callable[[LiveChannel], None] | None = None,
    ) -> CheckResult:
        result = CheckResult()
        opened = 0
        for cand in cands:
            ch = cand.channel
            known = self._seen.get(ch.stream_id)
            if known and self._clock() - known[0] < self._ttl:
                alive = known[1]
            elif result.busy:
                continue
            elif not self._idle():
                result.busy = True
                continue
            elif opened >= self._cap:
                result.unchecked += 1
                continue
            else:
                opened += 1
                alive = await self._probe(self._url_for(ch))
                self._seen[ch.stream_id] = (self._clock(), alive)
            if alive:
                result.live.append(ch)
                if on_live:
                    on_live(ch)
        return result
