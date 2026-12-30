"""Football fixtures, delayed scores, league tables and team badges (ADR 0017).

The data comes from football-data.org's free plan, which the user signs up for and pastes
a key for. The key lives in the keychain (``iptv_core.secrets``). The free plan gives
fixtures, **delayed** scores and tables, but no match clock, so nothing here promises one.
Badges are downloaded to the user's own cache folder, never into the repository.

Like the guide (CLAUDE.md rule 6) this never blocks playback: every failure is a
:class:`ScoresError` the caller shows or ignores.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from platformdirs import user_cache_path

from iptv_core.redact import redact

log = logging.getLogger(__name__)

API = "https://api.football-data.org/v4"
APP_NAME = "open-iptv-player"
FREE_COMPETITIONS = {
    "PL": "Premier League",
    "ELC": "Championship",
    "CL": "Champions League",
    "PD": "La Liga",
    "BL1": "Bundesliga",
    "SA": "Serie A",
    "FL1": "Ligue 1",
    "DED": "Eredivisie",
    "PPL": "Primeira Liga",
    "BSA": "Brasileirão",
    "WC": "World Cup",
    "EC": "European Championship",
}
"""Competition codes the free plan covers (12). Others answer 403, which is handled."""

Status = Literal["upcoming", "live", "finished", "other"]
_STATUS: dict[str, Status] = {
    "SCHEDULED": "upcoming",
    "TIMED": "upcoming",
    "IN_PLAY": "live",
    "PAUSED": "live",
    "FINISHED": "finished",
    "AWARDED": "finished",
}
_CREST_EXT = re.compile(r"\.(svg|png|jpg|jpeg|webp)$", re.IGNORECASE)


class ScoresError(Exception):
    """The scores service failed. The message never contains the key."""


@dataclass(frozen=True, slots=True)
class Team:
    id: int
    name: str
    short_name: str
    crest_url: str | None


@dataclass(frozen=True, slots=True)
class Match:
    competition: str
    kickoff: datetime
    status: Status
    home: Team
    away: Team
    home_goals: int | None
    away_goals: int | None
    crest_home: Path | None = None
    crest_away: Path | None = None


@dataclass(frozen=True, slots=True)
class TableRow:
    position: int
    team: Team
    played: int
    points: int
    goal_difference: int
    crest: Path | None = None


def _int(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def parse_team(raw: dict[str, Any]) -> Team:
    crest = raw.get("crest")
    return Team(
        id=_int(raw.get("id")) or 0,
        name=str(raw.get("name") or ""),
        short_name=str(raw.get("shortName") or raw.get("name") or ""),
        crest_url=crest if isinstance(crest, str) and crest.startswith("https://") else None,
    )


def parse_matches(data: dict[str, Any]) -> list[Match]:
    out: list[Match] = []
    for raw in data.get("matches") or []:
        try:
            kickoff = datetime.fromisoformat(str(raw["utcDate"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        full = (raw.get("score") or {}).get("fullTime") or {}
        out.append(
            Match(
                competition=str((raw.get("competition") or {}).get("name") or ""),
                kickoff=kickoff.astimezone(UTC),
                status=_STATUS.get(str(raw.get("status")), "other"),
                home=parse_team(raw.get("homeTeam") or {}),
                away=parse_team(raw.get("awayTeam") or {}),
                home_goals=_int(full.get("home")),
                away_goals=_int(full.get("away")),
            )
        )
    return sorted(out, key=lambda m: m.kickoff)


def parse_table(data: dict[str, Any]) -> list[TableRow]:
    standings = data.get("standings") or []
    total = next((s for s in standings if s.get("type") == "TOTAL"), None)
    if total is None and standings:
        total = standings[0]
    rows = []
    for raw in (total or {}).get("table") or []:
        rows.append(
            TableRow(
                position=_int(raw.get("position")) or 0,
                team=parse_team(raw.get("team") or {}),
                played=_int(raw.get("playedGames")) or 0,
                points=_int(raw.get("points")) or 0,
                goal_difference=_int(raw.get("goalDifference")) or 0,
            )
        )
    return rows


def default_crest_folder() -> Path:
    return user_cache_path(APP_NAME, appauthor=False) / "crests"


class ScoresClient:
    """Async client for football-data.org. Free plan: 10 requests a minute."""

    def __init__(
        self,
        key: str,
        *,
        http: httpx.AsyncClient | None = None,
        crest_folder: Path | None = None,
    ) -> None:
        self._key = key.strip()
        self._http = http or httpx.AsyncClient(timeout=15.0, follow_redirects=True)
        self._crests = crest_folder or default_crest_folder()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, **params: str) -> dict[str, Any]:
        try:
            resp = await self._http.get(
                f"{API}{path}",
                params=params,
                headers={"X-Auth-Token": self._key},
                follow_redirects=False,  # the key must never travel to another host
            )
        except httpx.HTTPError as exc:
            raise ScoresError(f"Could not reach the scores service ({type(exc).__name__})") from exc
        if resp.status_code in (400, 401):
            raise ScoresError("The scores service did not accept that key")
        if resp.status_code == 403:
            raise ScoresError("The free plan does not include that competition")
        if resp.status_code == 429:
            raise ScoresError("Too many requests to the scores service, try again in a minute")
        if resp.status_code != 200:
            raise ScoresError(f"The scores service answered {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ScoresError("The scores service sent something unreadable") from exc
        if not isinstance(data, dict):
            raise ScoresError("The scores service sent something unreadable")
        return data

    async def matches(
        self,
        competition: str,
        *,
        days_back: int = 3,
        days_ahead: int = 7,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> list[Match]:
        today = now()
        data = await self._get(
            f"/competitions/{competition}/matches",
            dateFrom=(today - timedelta(days=days_back)).date().isoformat(),
            dateTo=(today + timedelta(days=days_ahead)).date().isoformat(),
        )
        return parse_matches(data)

    async def table(self, competition: str) -> list[TableRow]:
        return parse_table(await self._get(f"/competitions/{competition}/standings"))

    async def crest(self, team: Team) -> Path | None:
        """Download a badge once into the user's cache folder. None if there is none."""
        if team.crest_url is None or not team.id:
            return None
        match = _CREST_EXT.search(team.crest_url)
        path = self._crests / f"{team.id}.{match.group(1).lower() if match else 'png'}"
        if path.exists():
            return path
        try:
            resp = await self._http.get(team.crest_url)
        except httpx.HTTPError as exc:
            log.info("Badge download failed: %s", redact(str(exc)))
            return None
        if resp.status_code != 200 or not resp.content:
            return None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(resp.content)
        except OSError:
            return None
        return path


@dataclass(frozen=True, slots=True)
class ServiceCheck:
    """What the free plan really gave on a trial run, for the Settings check."""

    competition: str
    matches: int
    live_or_scored: int
    table_rows: int
    badges_found: int
    badges_total: int
    problem: str | None = None

    def describe(self) -> str:
        if self.problem:
            return f"Sports service: {self.problem}"
        return (
            f"Sports service works. {self.competition}: {self.matches} matches this week, "
            f"{self.live_or_scored} with a score, {self.table_rows} table rows, "
            f"badges {self.badges_found} of {self.badges_total}. "
            "Scores on the free plan are delayed and have no match clock."
        )


async def check_service(client: ScoresClient, competition: str = "PL") -> ServiceCheck:
    name = FREE_COMPETITIONS.get(competition, competition)
    try:
        matches = await client.matches(competition)
        table = await client.table(competition)
    except ScoresError as exc:
        return ServiceCheck(name, 0, 0, 0, 0, 0, problem=str(exc))
    teams = {t.id: t for m in matches for t in (m.home, m.away)}
    teams.update({r.team.id: r.team for r in table})
    found = 0
    for team in list(teams.values())[:6]:  # a sample is enough to prove badges come through
        found += 1 if await client.crest(team) else 0
    sample = min(len(teams), 6)
    return ServiceCheck(
        name,
        len(matches),
        sum(1 for m in matches if m.home_goals is not None),
        len(table),
        found,
        sample,
    )


_ALIASES = {"utd": "united", "man": "manchester", "spurs": "tottenham", "wolves": "wolverhampton"}
_NOISE = {"fc", "afc", "cf", "sc", "the", "vs", "v", "live"}


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {_ALIASES.get(w, w) for w in words if w not in _NOISE}


def team_in_text(team: Team, text: str) -> bool:
    """True when a guide title such as 'Man Utd v Spurs' names this team."""
    wanted = _tokens(team.name) or _tokens(team.short_name)
    have = _tokens(text)
    short = _tokens(team.short_name)
    return bool(wanted and (wanted <= have or (short and short <= have)))


def match_for_programme(title: str, matches: list[Match]) -> Match | None:
    """The fixture a guide programme title is about, when both teams are named."""
    for m in matches:
        if team_in_text(m.home, title) and team_in_text(m.away, title):
            return m
    return None
