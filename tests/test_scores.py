from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from iptv_core.scores import (
    API,
    ScoresClient,
    ScoresError,
    check_service,
    match_for_programme,
    parse_matches,
    parse_table,
)

FIX = Path(__file__).parent / "fixtures"
MATCHES = json.loads((FIX / "scores_matches.json").read_text())
TABLE = json.loads((FIX / "scores_standings.json").read_text())
NOW = lambda: datetime(2026, 12, 30, 12, tzinfo=UTC)  # noqa: E731


def test_parse_matches_is_lenient_and_sorted() -> None:
    ms = parse_matches(MATCHES)
    assert [m.home.short_name for m in ms] == ["Arsenal", "Man United"]  # junk row dropped
    assert ms[0].status == "finished" and (ms[0].home_goals, ms[0].away_goals) == (2, 1)
    assert ms[1].status == "upcoming" and ms[1].home_goals is None
    assert ms[0].away.crest_url is None


def test_parse_table_accepts_string_numbers() -> None:
    rows = parse_table(TABLE)
    assert [(r.position, r.points, r.goal_difference) for r in rows] == [(1, 47, 25), (2, 40, 10)]


def test_guide_title_matches_fixture_despite_short_names() -> None:
    ms = parse_matches(MATCHES)
    assert match_for_programme("Man Utd v Spurs - Live", ms) is not None
    assert match_for_programme("Arsenal v Chelsea", ms) is ms[0]
    assert match_for_programme("Football Focus", ms) is None


@respx.mock
async def test_matches_sends_key_and_never_leaks_it_in_errors(tmp_path: Path) -> None:
    route = respx.get(f"{API}/competitions/PL/matches").respond(200, json=MATCHES)
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    ms = await client.matches("PL", now=NOW)
    assert len(ms) == 2
    req = route.calls.last.request
    assert req.headers["X-Auth-Token"] == "demo_key"
    assert req.url.params["dateFrom"] == "2026-12-27"
    respx.get(f"{API}/competitions/PL/standings").respond(403)
    with pytest.raises(ScoresError) as exc:
        await client.table("PL")
    assert "demo_key" not in str(exc.value)
    await client.aclose()


@respx.mock
@pytest.mark.parametrize(("status", "text"), [(401, "key"), (429, "Too many"), (500, "500")])
async def test_http_errors_become_scores_errors(status: int, text: str, tmp_path: Path) -> None:
    respx.get(f"{API}/competitions/PL/standings").respond(status)
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    with pytest.raises(ScoresError, match=text):
        await client.table("PL")
    await client.aclose()


@respx.mock
async def test_network_failure_is_a_scores_error(tmp_path: Path) -> None:
    respx.get(f"{API}/competitions/PL/standings").mock(side_effect=httpx.ConnectError("x"))
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    with pytest.raises(ScoresError, match="reach"):
        await client.table("PL")
    await client.aclose()


@respx.mock
async def test_crest_downloaded_once_and_missing_is_none(tmp_path: Path) -> None:
    route = respx.get("https://crests.example.invalid/57.png").respond(200, content=b"PNG")
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    arsenal, chelsea = (r.team for r in parse_table(TABLE))
    path = await client.crest(arsenal)
    assert path is not None and path.read_bytes() == b"PNG"
    assert await client.crest(arsenal) == path and route.call_count == 1
    assert await client.crest(chelsea) is None  # no badge on offer
    await client.aclose()


@respx.mock
async def test_check_service_reports_what_came_through(tmp_path: Path) -> None:
    respx.get(f"{API}/competitions/PL/matches").respond(200, json=MATCHES)
    respx.get(f"{API}/competitions/PL/standings").respond(200, json=TABLE)
    respx.get(url__startswith="https://crests.example.invalid/").respond(200, content=b"x")
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    check = await check_service(client)
    assert (check.matches, check.live_or_scored, check.table_rows) == (2, 1, 2)
    assert "delayed" in check.describe() and "badges 3 of 4" in check.describe()
    await client.aclose()


@respx.mock
async def test_check_service_reports_a_bad_key(tmp_path: Path) -> None:
    respx.get(url__startswith=API).respond(401)
    client = ScoresClient("demo_key", crest_folder=tmp_path)
    check = await check_service(client)
    assert "key" in check.describe() and "demo_key" not in check.describe()
    await client.aclose()
