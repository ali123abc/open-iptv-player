"""Small helpers for driving the Flutter web page through its accessibility tree."""

from __future__ import annotations

from playwright.sync_api import Page


def type_into(page: Page, label: str, text: str) -> None:
    """Focus a text box and type. The wait stops the first key being lost on focus."""
    page.get_by_role("textbox", name=label).click()
    page.wait_for_timeout(300)
    page.keyboard.type(text, delay=20)


def sign_in(page: Page, url: str, username: str, password: str) -> None:
    type_into(page, "Server URL", url)
    type_into(page, "Username", username)
    type_into(page, "Password", password)
    page.get_by_role("button", name="Sign in").click()


def screen_text(page: Page) -> str:
    return page.locator("flt-semantics-host").inner_text()


def media_time(page: Page) -> float:
    """Playback position of the newest video the page started, in seconds."""
    return float(page.evaluate("window.__media.length ? window.__media.at(-1).currentTime : -1"))


def wait_until_playing(page: Page, minimum: float = 0.5) -> None:
    page.wait_for_function(
        f"window.__media.length && window.__media.at(-1).currentTime > {minimum}", timeout=20_000
    )


def open_section(page: Page, name: str) -> None:
    page.get_by_role("button", name=name).first.click()
    page.wait_for_timeout(1500)


def leave_player(page: Page) -> None:
    """Show the player's bars and press Back. The bars have no accessible names."""
    page.mouse.move(600, 400)
    page.wait_for_timeout(300)
    page.mouse.move(620, 420)
    page.wait_for_timeout(500)
    page.mouse.click(36, 36)
