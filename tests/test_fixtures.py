"""Upcoming football from guide listings: reading titles, merging channels, filtering."""

from __future__ import annotations

from iptv_core.epg import Programme
from iptv_core.fixtures import read_title, upcoming
from iptv_core.models import LiveChannel

H = 3600.0
NOW = 1_000_000.0
A = LiveChannel(stream_id=1, name="UK | Demo Sport 1", category_id="1")
B = LiveChannel(stream_id=2, name="UK | Demo Sport 2", category_id="1")
C = LiveChannel(stream_id=3, name="UK | Demo News", category_id="1")


def prog(title: str, start: float, hours: float = 2, desc: str | None = None) -> Programme:
    return Programme("x", NOW + start * H, NOW + (start + hours) * H, title, desc)


def test_reads_teams_and_competition() -> None:
    assert read_title("Premier League: Northgate v Seaview") == (
        "Northgate",
        "Seaview",
        "Premier League",
    )
    assert read_title("Northgate vs. Seaview", "Live Bundesliga football") == (
        "Northgate",
        "Seaview",
        "Bundesliga",
    )
    assert read_title("Northgate - Seaview LIVE HD", "Soccer")[:2] == ("Northgate", "Seaview")
    assert read_title("Football League Show") == (None, None, "Football")


def test_merges_one_match_across_channels_and_sorts() -> None:
    found = upcoming(
        {
            A.stream_id: [
                prog("Premier League: Northgate v Seaview", 2),
                prog("FA Cup: Dunmore v Ashby", 1),
            ],
            B.stream_id: [prog("Northgate v Seaview", 2.05, desc="Premier League football")],
        },
        [A, B],
        NOW,
        NOW + 24 * H,
    )
    assert [f.label for f in found] == ["Dunmore v Ashby", "Northgate v Seaview"]
    assert [c.stream_id for c in found[1].channels] == [1, 2]
    assert found[1].competition == "Premier League"


def test_skips_replays_non_football_and_the_past_or_far_future() -> None:
    found = upcoming(
        {
            A.stream_id: [
                prog("Premier League Highlights", 1),
                prog("Premier League: Old v Game", -5, 2),
                prog("Premier League: Far v Away", 40),
                prog("Premier League: Lowtown v Nowhere", -1, 2),
            ],
            C.stream_id: [prog("Evening News", 1)],
        },
        [A, C],
        NOW,
        NOW + 24 * H,
    )
    assert [f.label for f in found] == ["Lowtown v Nowhere"]
    assert found[0].on_air(NOW) and 0.4 < found[0].progress(NOW) < 0.6


def test_same_teams_at_different_times_stay_apart() -> None:
    found = upcoming(
        {
            A.stream_id: [prog("FA Cup: Dunmore v Ashby", 1)],
            B.stream_id: [prog("FA Cup: Dunmore v Ashby", 10)],
        },
        [A, B],
        NOW,
        NOW + 24 * H,
    )
    assert len(found) == 2


def test_unknown_channels_are_ignored() -> None:
    assert upcoming({99: [prog("FA Cup: Dunmore v Ashby", 1)]}, [A], NOW, NOW + 24 * H) == []


def test_highlights_are_football_recaps_one_per_title() -> None:
    from iptv_core.fixtures import highlights

    found = highlights(
        {
            A.stream_id: [
                prog("Premier League Highlights", 1),
                prog("Premier League Highlights", 3),
                prog("Gardening Highlights", 1),
                prog("Premier League: Northgate v Seaview", 1),
            ],
            B.stream_id: [prog("Match of the Day", 2, desc="Premier League football")],
        },
        [A, B],
        NOW,
        NOW + 24 * H,
    )
    assert [(h.title, h.channel.stream_id) for h in found] == [
        ("Premier League Highlights", 1),
        ("Match of the Day", 2),
    ]


def test_odd_titles_and_zero_length_slots() -> None:
    long = "A" * 45
    assert read_title(f"Premier League: {long} v Seaview")[:2] == (None, None)
    assert read_title("Premier League: Northgate x Seaview")[:2] == ("Northgate", "Seaview")
    assert read_title("Premier League: Northgate \u2013 Seaview")[:2] == ("Northgate", "Seaview")
    found = upcoming({A.stream_id: [prog("Premier League: A v B", 1, 0)]}, [A], NOW, NOW + H * 5)
    assert found[0].progress(NOW + 2 * H) == 0.0


def test_team_channels_find_club_channels_and_their_next_match() -> None:
    from iptv_core.fixtures import team_channels, team_key

    assert team_key("UK | Aston Villa TV HD") == team_key("Aston Villa FC") == "astonvilla"
    villa = LiveChannel(stream_id=9, name="UK | Aston Villa TV HD", category_id="2")
    other = LiveChannel(stream_id=10, name="Demo Film", category_id="2")
    fixtures = upcoming(
        {
            A.stream_id: [
                prog("Premier League: Aston Villa v Seaview", 30),
                prog("Premier League: Northgate v Aston Villa", 3),
            ]
        },
        [A],
        NOW,
        NOW + 48 * H,
    )
    found = team_channels([villa, other, A], fixtures, NOW)
    assert [(t.team, t.channel.stream_id) for t in found] == [("Aston Villa", 9)]
    assert found[0].next_match is not None and found[0].next_match.start == NOW + 3 * H
    assert team_channels([villa], fixtures, NOW + 100 * H) == []


def test_other_sports_and_vague_titles_are_not_football() -> None:
    """What Ali's Mac showed: golf, radio, numbered channels and classics were let in."""
    found = upcoming(
        {
            A.stream_id: [
                prog("Abu Dhabi Championship: Giorno 4", -1),
                prog("PGA Championship: Day 1", -1),
                prog("Premiere 2", -1, desc="Football from the Bundesliga"),
                prog("Bayern M. - Inter 2010 \u2014 2010, Finale", -1, desc="Champions League"),
                prog("90 in 60 \u2014 UEFA Champions League", 1),
                prog("BBC Radio Suffolk Sport", 1, desc="Football commentary"),
                prog("All Elite Wrestling", 1, desc="football fans"),
                prog("Northgate v Seaview", 1, desc="Live Premier League football"),
            ]
        },
        [A],
        NOW,
        NOW + 24 * H,
    )
    assert [f.label for f in found] == ["Northgate v Seaview"]
    assert found[0].competition == "Premier League"


def test_competition_is_a_recognised_name_or_football() -> None:
    assert read_title("EFL Championship: A v B")[2] == "EFL Championship"
    assert read_title("Sky Bet Championship: A v B")[2] == "EFL Championship"
    assert read_title("Some Show: A v B", "soccer")[2] == "Football"
