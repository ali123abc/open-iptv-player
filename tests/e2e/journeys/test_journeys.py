"""The user journeys that matter most, driven in a real browser against the fake server."""

from __future__ import annotations

import pytest
from fake_xtream import FakeXtreamServer
from helpers import (
    leave_player,
    media_time,
    open_section,
    screen_text,
    sign_in,
    wait_until_playing,
)
from playwright.sync_api import Page, expect

pytest_plugins = ["e2e_fixtures"]
pytestmark = pytest.mark.e2e


def test_wrong_password_is_refused(page: Page, fake: FakeXtreamServer) -> None:
    sign_in(page, fake.url, "demo_user", "not-the-password")
    expect(page.get_by_text("The username or password was not accepted.")).to_be_visible()


def test_sign_in_shows_live_tv_categories(page: Page, login: tuple[str, str, str]) -> None:
    sign_in(page, *login)
    expect(page.get_by_text("Demo | News").first).to_be_visible()
    expect(page.get_by_text("Demo | Sport").first).to_be_visible()


def test_open_a_live_category_and_channel(page: Page, login: tuple[str, str, str]) -> None:
    sign_in(page, *login)
    page.get_by_role("button", name="Demo | Sport").click()
    # a button, or a progress bar once the guide has loaded
    channel = page.get_by_label("Demo Sport One").first
    expect(channel).to_be_visible()
    # on the name, away from the favourite star; forced, as the guide's bar sits over the row
    channel.click(position={"x": 100, "y": 20}, force=True)
    wait_until_playing(page)


def test_search_finds_a_movie(page: Page, login: tuple[str, str, str]) -> None:
    sign_in(page, *login)
    open_section(page, "Movies")  # search only covers categories that were opened once
    expect(page.get_by_text("Moonlit Harbour").first).to_be_visible()
    open_section(page, "Search")
    page.get_by_role("textbox").first.click()
    page.wait_for_timeout(300)
    page.keyboard.type("orchard", delay=20)
    expect(page.get_by_text("The Quiet Orchard (2023)").first).to_be_visible()
    assert "Moonlit" not in screen_text(page)


def _open_movie(page: Page) -> None:
    open_section(page, "Movies")
    page.get_by_text("Moonlit Harbour").first.click()
    expect(page.get_by_role("button", name="Play")).to_be_visible()


def test_play_a_movie_and_position_moves(page: Page, login: tuple[str, str, str]) -> None:
    sign_in(page, *login)
    _open_movie(page)
    page.get_by_role("button", name="Play").click()
    wait_until_playing(page)
    start = media_time(page)
    page.wait_for_timeout(5000)
    assert media_time(page) >= start + 4.0


def test_reopening_a_movie_resumes_near_the_saved_position(
    page: Page, login: tuple[str, str, str]
) -> None:
    sign_in(page, *login)
    _open_movie(page)
    page.get_by_role("button", name="Play").click()
    wait_until_playing(page)
    page.keyboard.press("ArrowRight")  # skip 30 s: positions under 30 s are not kept
    page.wait_for_function("window.__media.at(-1).currentTime > 30", timeout=10_000)
    saved = media_time(page)
    leave_player(page)
    expect(page.get_by_text("Cast: Demo Actor")).to_be_visible()  # back on the film's page
    page.mouse.click(44, 44)  # its own Back arrow, to the film list
    page.get_by_text("Moonlit Harbour").first.click()
    resume = page.get_by_role("button", name="Resume from")
    expect(resume).to_be_visible()
    resume.click()
    page.wait_for_function("window.__media.length", timeout=20_000)
    page.wait_for_timeout(3000)
    assert abs(media_time(page) - saved) < 10, media_time(page)


def test_guide_tab_shows_programmes_and_plays_a_channel(
    page: Page, login: tuple[str, str, str]
) -> None:
    sign_in(page, *login)
    page.get_by_role("button", name="Demo | News").click()
    # No guide address typed in: the app asks the account for its own guide, so the
    # channel row already says what is on.
    expect(page.get_by_label("Demo News One Demo Bulletin").first).to_be_visible()
    open_section(page, "Guide")
    expect(page.get_by_text("Demo Bulletin").first).to_be_visible()
    page.keyboard.press("Enter")  # OK on the selected programme plays its channel
    wait_until_playing(page)


def test_sports_tab_opens_and_says_when_the_guide_has_no_football(
    page: Page, login: tuple[str, str, str]
) -> None:
    sign_in(page, *login)
    open_section(page, "Sports")
    expect(
        page.get_by_text("No football found in the guide for the next two days.")
    ).to_be_visible()
