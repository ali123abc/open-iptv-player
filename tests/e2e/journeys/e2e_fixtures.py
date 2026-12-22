"""Fixtures for the browser journeys: fake server, the web app and a Chromium page.

This is a plugin loaded by the test module, not a conftest.py: that module name is already
taken by tests/conftest.py.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from fake_xtream import DEMO_PASSWORD, DEMO_USER, FakeXtreamServer
from playwright.sync_api import Browser, Page, Route, sync_playwright

ARTIFACTS = Path(__file__).resolve().parents[3] / "e2e-artifacts"
E2E = Path(__file__).resolve().parent.parent
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "xtream.example.invalid"}
# Flutter web loads its fallback fonts from Google's font host. Fonts only: nothing a provider
# or the app could send data to.
FONT_HOST = "fonts.gstatic.com"
CANVASKIT = "https://www.gstatic.com/flutter-canvaskit/"
# Playwright's own Chromium by default; a different build can be named for odd setups.
CHROMIUM_PATH_ENV = "E2E_CHROMIUM_PATH"


# The video element is created by the player library and never put in the page, so remember
# every one that starts playing. Tests read the position from ``window.__media``.
TRACK_MEDIA = """
window.__media = [];
const play = HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play = function () {
  if (!window.__media.includes(this)) window.__media.push(this);
  return play.apply(this, arguments);
};
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def web_app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The app served as a web page, with its own empty data folder and keychain.

    One per test, so no test starts already signed in or with another test's history.
    """
    port = free_port()
    data = tmp_path_factory.mktemp("app-data")
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, str(E2E / "web_app.py"), str(port), str(data)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(url, timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            pytest.fail("the web app did not start")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture
def fake() -> Iterator[FakeXtreamServer]:
    with FakeXtreamServer() as server:
        yield server


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    import os

    with sync_playwright() as p:
        path = os.environ.get(CHROMIUM_PATH_ENV)
        b = p.chromium.launch(
            executable_path=path or None,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        yield b
        b.close()


@pytest.fixture
def page(
    request: pytest.FixtureRequest, browser: Browser, web_app: str, fake: FakeXtreamServer
) -> Iterator[Page]:
    """A page that can only reach localhost. Anything else makes the test fail."""
    context = browser.new_context(viewport={"width": 1200, "height": 800})
    pg = context.new_page()
    outside: list[str] = []

    def allowed(url: str) -> bool:
        parts = urlsplit(url)
        font = parts.hostname == FONT_HOST and parts.path.startswith("/s/")
        return font or parts.hostname in ALLOWED_HOSTS or url.startswith(("data:", "blob:"))

    def guard(route: Route) -> None:
        url = route.request.url
        if url.startswith(CANVASKIT):  # Flutter's renderer: served from the app's own copy
            name = url.split("/flutter-canvaskit/")[1].split("/", 1)[1]
            with urllib.request.urlopen(f"{web_app}/canvaskit/{name}") as r:  # noqa: S310
                body = r.read()
            kind = "application/wasm" if name.endswith(".wasm") else "text/javascript"
            headers = {"access-control-allow-origin": "*"}
            route.fulfill(body=body, content_type=kind, headers=headers)
        elif allowed(url):
            route.continue_()
        else:
            outside.append(url)
            route.abort()

    context.route("**/*", guard)
    context.add_init_script(TRACK_MEDIA)
    context.tracing.start(screenshots=True, snapshots=True)
    pg.goto(web_app)
    pg.wait_for_selector("flt-semantics-placeholder", state="attached", timeout=30_000)
    pg.evaluate("document.querySelector('flt-semantics-placeholder').click()")
    yield pg
    failed = getattr(request.node, "rep_call", None) is not None and request.node.rep_call.failed
    if failed:  # screenshots and a trace only when something went wrong
        ARTIFACTS.mkdir(exist_ok=True)
        pg.screenshot(path=str(ARTIFACTS / f"{request.node.name}.png"))
        context.tracing.stop(path=str(ARTIFACTS / f"{request.node.name}.zip"))
    else:
        context.tracing.stop()
    context.close()
    assert not outside, f"the app tried to reach hosts outside localhost: {outside}"


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Iterator[None]:
    report = yield
    setattr(item, f"rep_{report.when}", report)
    return report


@pytest.fixture
def login(fake: FakeXtreamServer) -> tuple[str, str, str]:
    return fake.url, DEMO_USER, DEMO_PASSWORD
