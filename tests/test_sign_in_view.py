"""The sign-in form off-screen: field order, submitting, and its messages."""

from __future__ import annotations

from typing import Any, cast

import flet as ft
import pytest

from iptv_app.account import SignInResult
from iptv_app.views import sign_in
from iptv_core import Credentials


class Form:
    def __init__(self) -> None:
        self.signed_in: list[Credentials] = []

        async def done(creds: Credentials) -> None:
            self.signed_in.append(creds)

        outer = cast(ft.Container, sign_in.sign_in_view(done))
        card = cast(ft.Container, cast(ft.Column, outer.content).controls[0])
        controls = cast(ft.Column, card.content).controls
        self.fields = [c for c in controls if isinstance(c, ft.TextField)]
        self.button = next(c for c in controls if isinstance(c, ft.FilledButton))
        self.warning, self.status = [c for c in controls if isinstance(c, ft.Text)][-2:]

    def fill(self, *values: str) -> None:
        for field, value in zip(self.fields, values, strict=True):
            field.value = value


@pytest.fixture
def form(monkeypatch: pytest.MonkeyPatch) -> Form:
    for control in (ft.Text, ft.FilledButton):
        monkeypatch.setattr(control, "update", lambda self: None)  # not on a page
    return Form()


@pytest.mark.parametrize("how", ["enter", "button"])
async def test_enter_or_the_button_signs_in(
    form: Form, how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    submit = form.fields[2].on_submit if how == "enter" else form.button.on_click

    async def accept(_: Credentials) -> SignInResult:
        assert form.button.disabled and form.status.value == "Checking your account…"
        await cast(Any, submit)(None)  # pressed again while checking: ignored
        return SignInResult()

    monkeypatch.setattr(sign_in, "check_account", accept)
    assert [f.label for f in form.fields] == ["Server URL", "Username", "Password"]
    form.fill("https://xtream.example.invalid", " demo_user ", "demo_pass")
    await cast(Any, submit)(None)
    assert form.fields[2].password
    assert form.signed_in == [
        Credentials("https://xtream.example.invalid", "demo_user", "demo_pass")
    ]


async def test_a_rejected_account_shows_the_error_and_can_retry(
    form: Form, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def reject(_: Credentials) -> SignInResult:
        return SignInResult(error="The username or password was not accepted.")

    monkeypatch.setattr(sign_in, "check_account", reject)
    assert not form.status.visible
    form.fill("https://xtream.example.invalid", "demo_user", "demo_pass")
    await cast(Any, form.fields[2].on_submit)(None)
    assert form.status.visible and form.status.color == ft.Colors.ERROR
    assert form.status.value == "The username or password was not accepted."
    assert not form.button.disabled and form.signed_in == []


def test_plain_http_shows_the_warning(form: Form) -> None:
    server = form.fields[0]
    for scheme, shown in (("http", True), ("https", False)):
        server.value = f"{scheme}://xtream.example.invalid"
        cast(Any, server.on_change)(None)
        assert form.warning.visible is shown


async def test_the_keyboards_next_key_moves_through_the_fields(
    form: Form, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A TV remote has no Tab key: the on-screen keyboard's Next key must move on."""
    server, username, password = form.fields
    focused: list[ft.TextField] = []

    async def record(self: ft.TextField) -> None:
        focused.append(self)

    monkeypatch.setattr(ft.TextField, "focus", record)
    for source in (server, username):
        assert source.on_submit is not None
        await cast(Any, source.on_submit)(None)
    assert focused == [username, password]
    assert [f.text_input_action for f in form.fields] == [
        ft.TextInputAction.NEXT,
        ft.TextInputAction.NEXT,
        ft.TextInputAction.DONE,
    ]


async def test_arrow_keys_move_focus_down_and_up_the_form(
    form: Form, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A focused text box keeps the arrow keys, so the screen moves focus itself."""
    outer = sign_in.sign_in_view(cast(Any, None))
    focused: list[object] = []

    async def record(self: ft.Control) -> None:
        focused.append(self)

    monkeypatch.setattr(ft.TextField, "focus", record)
    monkeypatch.setattr(ft.FilledButton, "focus", record)
    server, username, password, button = outer.order
    assert not await outer.handle_key("Enter")
    for key in ("Arrow Down", "Arrow Down", "Arrow Down", "Arrow Down", "Arrow Up"):
        assert await outer.handle_key(key)
    assert focused == [username, password, button, button, password]
    outer.order[0].on_focus(None)  # type: ignore[misc]
    assert outer.current == 0 and server is outer.order[0]
