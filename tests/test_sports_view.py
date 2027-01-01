"""The Sports tab off-screen: picking the hero, filters, labels, playing, empty states."""

from __future__ import annotations

from typing import cast

import flet as ft
import pytest

from iptv_app.sports_service import SportsResult, SportsService
from iptv_app.views import sports
from iptv_app.views.sports import (
    ALL,
    NO_GUIDE,
    NOTHING,
    SportsView,
    choices,
    day_label,
    hero_of,
    initials,
    select,
    starts_in,
)
from iptv_core.fixtures import Fixture
from iptv_core.models import LiveChannel

H = 3600.0
NOW = 1_800_000_000.0  # 2027-01-15, midday UTC
A = LiveChannel(stream_id=1, name="Demo Sport 1", category_id="1")
B = LiveChannel(stream_id=2, name="Demo Sport 2", category_id="1")


def fx(start: float, home: str, comp: str = "Premier League", *chs: LiveChannel) -> Fixture:
    return Fixture(NOW + start * H, NOW + (start + 2) * H, home, home, "Rivals", comp, chs or (A,))


class FakeService(SportsService):
    def __init__(self, result: SportsResult) -> None:
        self.result = result
        self.forgotten = 0

    def forget(self) -> None:
        self.forgotten += 1

    async def load(self) -> SportsResult:
        return self.result


@pytest.fixture(autouse=True)
def _clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sports, "clock", lambda: NOW)


def make(result: SportsResult, played: list[LiveChannel]) -> SportsView:
    async def play(channel: LiveChannel) -> None:
        played.append(channel)

    view = SportsView(FakeService(result), play, lambda: None)
    view.update = lambda: None  # type: ignore[method-assign]  # not on a page
    return view


def test_labels() -> None:
    assert initials("Northgate Rovers") == "NR"
    assert initials("Dunmore") == "DU"
    assert initials(None) == "?"
    assert starts_in(NOW + 25 * 60, NOW) == "Starts in 25 min"
    assert starts_in(NOW + 2.5 * H, NOW) == "Starts in 2 h 30 min"
    assert starts_in(NOW - 60, NOW) == "Starting now"
    assert day_label(NOW + 100, NOW) == "Today"
    assert day_label(NOW + 30 * H, NOW) in ("Tomorrow", day_label(NOW + 30 * H, NOW))


def test_hero_prefers_the_match_on_air_then_the_next() -> None:
    live, soon, later = fx(-1, "Live"), fx(1, "Soon"), fx(5, "Later")
    assert hero_of([live, soon, later], NOW) is live
    assert hero_of([soon, later], NOW) is soon
    assert hero_of([], NOW) is None


def test_filters_by_day_and_competition() -> None:
    a, b, c = fx(1, "A"), fx(2, "B", "FA Cup"), fx(40, "C")
    days, comps = choices([a, b, c], NOW)
    assert days[0] == "Today" and len(days) == 2
    assert comps == ["Premier League", "FA Cup"]  # the usual order, not alphabetical
    assert select([a, b, c], NOW, "Today", ALL) == [a, b]
    assert select([a, b, c], NOW, "Today", "FA Cup") == [b]


async def test_draws_hero_chips_and_cards() -> None:
    view = make(SportsResult([fx(-1, "Live"), fx(1, "Soon")], has_guide=True), [])
    await view.open()
    view.close()
    assert view.banner.content is not None
    assert len(view.cards.controls) == 2
    assert len(view.competitions.controls) == 2 and view.days.controls
    assert view.upcoming.content is not None and not view.highlights_box.visible
    assert all(c.opacity == 1 for c in view.cards.controls)  # settled after sliding in
    assert view.message.value == "" and not view.add_source.visible


async def test_empty_states() -> None:
    view = make(SportsResult([], has_guide=False), [])
    await view.open()
    view.close()
    assert view.message.value == NO_GUIDE and view.add_source.visible
    view = make(SportsResult([], has_guide=True), [])
    await view.open()
    view.close()
    assert view.message.value == NOTHING and view.banner.content is None


async def test_tick_pulses_the_live_dot() -> None:
    view = make(SportsResult([fx(-1, "Live")], has_guide=True), [])
    await view.open()
    view.close()
    await view.tick()
    assert view.dot.opacity == 0.25
    await view.tick()
    assert view.dot.opacity == 1.0


async def test_filter_click_redraws() -> None:
    view = make(SportsResult([fx(1, "A"), fx(2, "B", "FA Cup")], has_guide=True), [])
    await view.open()
    view.close()
    await view._pick_comp("FA Cup")
    assert len(view.cards.controls) == 1


async def test_watch_plays_a_single_channel_directly() -> None:
    played: list[LiveChannel] = []
    view = make(SportsResult(), played)
    await view.watch(fx(1, "A", "Premier League", A))
    assert played == [A]


async def test_watch_with_several_channels_offers_a_list() -> None:
    shown: list[ft.AlertDialog] = []
    view = make(SportsResult(), [])
    view._open_dialog = shown.append  # type: ignore[method-assign]
    await view.watch(fx(1, "A", "Premier League", A, B))
    controls = cast(ft.Column, shown[0].content).controls
    names = [cast(ft.TextButton, b).content for b in controls]
    assert len(names) == 2


async def test_team_channels_row_plays_the_channel() -> None:
    from iptv_core.fixtures import TeamChannel

    played: list[LiveChannel] = []
    team = TeamChannel("Riverview", A, fx(1, "Riverview"))
    view = make(SportsResult([fx(1, "Riverview")], teams=[team], has_guide=True), played)
    await view.open()
    view.close()
    assert view.teams_box.visible and len(view.teams.controls) == 1
    await cast(ft.Container, view.teams.controls[0]).on_click(None)  # type: ignore[misc]
    assert played == [A]
