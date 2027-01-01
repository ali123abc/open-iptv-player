"""Upcoming football matches, built from guide listings across many channels.

A guide lists one programme per channel, so the same match shows up on several channels
with slightly different titles. ``upcoming`` finds the football programmes, reads the two
teams and the competition from the title where it can, and merges listings of the same
match into one ``Fixture`` that lists every channel carrying it. Nothing here raises
(rule 6): a title that cannot be read is still a fixture, just without team names.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from iptv_core.epg import Programme
from iptv_core.football import FOOTBALL, NOT_LIVE
from iptv_core.models import LiveChannel

KICKOFF_SLACK = 600.0  # listings of one match may differ by this many seconds
# "Arsenal v Chelsea", "Arsenal vs. Chelsea", "Arsenal - Chelsea", "Arsenal x Chelsea"
_TEAMS = re.compile(
    r"^(?P<home>.+?)\s+(?:v|vs\.?|x|-|\u2013|\u2014)\s+(?P<away>.+)$", re.IGNORECASE
)
# A prefix such as "Premier League:" or "Football - " in front of the teams.
_PREFIX = re.compile(r"^(?P<comp>[^:]{3,40}):\s*(?P<rest>.+)$")
_NOISE = re.compile(r"\b(?:live|hd|fhd|uhd|4k|football|soccer)\b|[\[\(].*?[\]\)]", re.IGNORECASE)


# Competitions worth a tile, in the order shown: (name shown, words that mean it).
COMPETITIONS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rf"\b(?:{words})\b", re.IGNORECASE))
    for name, words in (
        ("Premier League", "premier league"),
        ("Champions League", "champions league"),
        ("Europa League", "europa league"),
        ("Conference League", "conference league"),
        ("EFL Championship", "efl championship|sky bet championship"),
        ("EFL", "efl"),
        ("FA Cup", "fa cup"),
        ("Carabao Cup", "carabao cup"),
        ("Scottish Premiership", "scottish premiership"),
        ("La Liga", "la liga|laliga|copa del rey"),
        ("Serie A", "serie a"),
        ("Bundesliga", "bundesliga"),
        ("Ligue 1", "ligue 1"),
        ("Eredivisie", "eredivisie"),
        ("World Cup", "world cup"),
        ("Euros", r"euro 20\d\d"),
        ("Nations League", "nations league"),
        ("Super Cup", "super cup"),
    )
)
OTHER_SPORT = re.compile(
    r"\b(?:golf|pga|lpga|tennis|atp|wta|rugby|cricket|wrestling|wwe|aew|nba|nfl|nhl|mlb|"
    r"racing|formula|f1|motogp|darts|snooker|boxing|ufc|mma|basketball|baseball|"
    r"hockey|cycling|athletics|swimming|radio)\b",
    re.IGNORECASE,
)
SHOW_TITLE = re.compile(r"\b\d+ in \d+\b", re.IGNORECASE)  # "90 in 60": a round-up show
OLD_YEAR = re.compile(r"\b(?:19\d\d|20[01]\d|202[0-5])\b")  # a past year in a title: a replay


def competition_of(text: str) -> str | None:
    """The recognised competition named in ``text``, or ``None``."""
    return next((name for name, pattern in COMPETITIONS if pattern.search(text)), None)


@dataclass(frozen=True)
class Fixture:
    start: float
    stop: float
    title: str
    home: str | None
    away: str | None
    competition: str
    channels: tuple[LiveChannel, ...]

    def on_air(self, at: float) -> bool:
        return self.start <= at < self.stop

    def progress(self, at: float) -> float:
        """How far through the listed slot ``at`` is, 0 to 1."""
        if self.stop <= self.start:
            return 0.0
        return min(1.0, max(0.0, (at - self.start) / (self.stop - self.start)))

    @property
    def label(self) -> str:
        return f"{self.home} v {self.away}" if self.home and self.away else self.title


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _NOISE.sub(" ", text)).strip(" -\u2013\u2014:|")


def read_title(title: str, description: str | None = None) -> tuple[str | None, str | None, str]:
    """``(home, away, competition)`` from a programme; teams are ``None`` if not found."""
    competition = ""
    body = title.strip()
    prefix = _PREFIX.match(body)
    if prefix:
        competition, body = prefix["comp"], prefix["rest"]
    found = _TEAMS.match(body)
    home = away = None
    if found:
        home, away = _clean(found["home"]), _clean(found["away"])
        if (
            not home
            or not away
            or len(home) > 40
            or len(away) > 40
            or FOOTBALL.search(home)
            or FOOTBALL.search(away)
        ):
            home = away = None
    known = competition_of(f"{competition} {title} {description or ''}")
    return home, away, known or "Football"


def _key(home: str | None, away: str | None, title: str) -> str:
    """Same match, same key, however the channel spells it."""
    if home and away:
        return re.sub(r"[^a-z0-9]+", "", f"{home}{away}".lower())
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def is_match_programme(prog: Programme) -> bool:
    """A football programme that is a live game, not a replay, highlights or another sport.

    A title that names football itself is enough. One that only the description calls
    football must read as "A v B", or a film or show that mentions the game would pass.
    """
    title = prog.title
    if any(r.search(title) for r in (NOT_LIVE, OTHER_SPORT, OLD_YEAR, SHOW_TITLE)):
        return False
    if FOOTBALL.search(title):
        return True
    if not FOOTBALL.search(prog.description or "") or OTHER_SPORT.search(prog.description or ""):
        return False
    home, away, _ = read_title(title, prog.description)
    return home is not None and away is not None


@dataclass
class _Slot:
    start: float
    stop: float
    title: str
    home: str | None
    away: str | None
    competition: str
    channels: dict[int, LiveChannel]


def upcoming(
    listings: Mapping[str, Iterable[Programme]],
    channels: Iterable[LiveChannel],
    at: float,
    until: float,
) -> list[Fixture]:
    """Football on air at ``at`` or starting before ``until``, soonest first.

    ``listings`` maps a channel name to its programmes; channels sharing a name share
    them. Listings of one match (same teams, kick-offs within ten minutes) are merged.
    """
    by_name: dict[str, list[LiveChannel]] = {}
    for ch in channels:
        by_name.setdefault(ch.name, []).append(ch)
    merged: dict[str, list[_Slot]] = {}
    for name, progs in listings.items():
        for prog in progs:
            if prog.stop <= at or prog.start >= until or not is_match_programme(prog):
                continue
            home, away, comp = read_title(prog.title, prog.description)
            slots = merged.setdefault(_key(home, away, prog.title), [])
            slot = next((s for s in slots if abs(s.start - prog.start) < KICKOFF_SLACK), None)
            if slot is None:
                slot = _Slot(prog.start, prog.stop, prog.title, home, away, comp, {})
                slots.append(slot)
            for ch in by_name.get(name, []):
                slot.channels[ch.stream_id] = ch
    out = [
        Fixture(
            s.start,
            s.stop,
            s.title,
            s.home,
            s.away,
            s.competition,
            tuple(sorted(s.channels.values(), key=lambda c: c.name)),
        )
        for slots in merged.values()
        for s in slots
        if s.channels
    ]
    return sorted(out, key=lambda f: (f.start, f.label))


HIGHLIGHT = re.compile(
    r"\b(?:highlights?|goals|recap|round-?up|match of the day|best of|replay)\b", re.IGNORECASE
)


@dataclass(frozen=True)
class Highlight:
    title: str
    start: float
    stop: float
    channel: LiveChannel


def highlights(
    listings: Mapping[str, Iterable[Programme]],
    channels: Iterable[LiveChannel],
    at: float,
    until: float,
    limit: int = 6,
) -> list[Highlight]:
    """Football highlights and recap programmes on air or coming up, one per title."""
    by_name: dict[str, LiveChannel] = {}
    for ch in channels:
        by_name.setdefault(ch.name, ch)
    found: dict[str, Highlight] = {}
    for name, progs in listings.items():
        channel = by_name.get(name)
        for prog in progs:
            if channel is None or prog.stop <= at or prog.start >= until:
                continue
            if not HIGHLIGHT.search(prog.title):
                continue
            if not FOOTBALL.search(f"{prog.title} {prog.description or ''}"):
                continue
            key = re.sub(r"[^a-z0-9]+", "", prog.title.lower())
            if key not in found or prog.start < found[key].start:
                found[key] = Highlight(prog.title, prog.start, prog.stop, channel)
    return sorted(found.values(), key=lambda h: h.start)[:limit]


_CLUB_WORDS = re.compile(
    r"\b(?:fc|afc|cf|sc|ac|hd|fhd|uhd|sd|4k|tv|channel|live|club|official|1080p|720p)\b",
    re.IGNORECASE,
)


def team_key(name: str) -> str:
    """A club or channel name reduced so ``UK | Aston Villa TV HD`` equals ``Aston Villa FC``."""
    name = name.rsplit("|", 1)[-1]
    name = re.sub(r"[\[\(].*?[\]\)]", " ", name)
    return re.sub(r"[^a-z0-9]+", "", _CLUB_WORDS.sub(" ", name.lower()))


@dataclass(frozen=True)
class TeamChannel:
    team: str
    channel: LiveChannel
    next_match: Fixture | None  # the team's match on air or next to start, if the guide has one


def team_channels(
    channels: Iterable[LiveChannel], fixtures: Iterable[Fixture], at: float
) -> list[TeamChannel]:
    """Channels named after a club that plays in ``fixtures``, with that club's next match.

    The provider points such a channel at whatever carries the club's game, so it is
    offered as it is. A club with no match in the guide window is not found this way.
    """
    games: dict[str, list[Fixture]] = {}
    names: dict[str, str] = {}
    for fx in sorted(fixtures, key=lambda f: f.start):
        for team in (fx.home, fx.away):
            if team and fx.stop > at and (key := team_key(team)):
                games.setdefault(key, []).append(fx)
                names.setdefault(key, team)
    out: dict[str, TeamChannel] = {}
    for ch in channels:
        key = team_key(ch.name)
        if key in games and key not in out:
            out[key] = TeamChannel(names[key], ch, games[key][0])
    return sorted(out.values(), key=lambda t: (t.next_match.start if t.next_match else 0, t.team))
