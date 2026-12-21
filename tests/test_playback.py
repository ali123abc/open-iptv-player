from __future__ import annotations

import asyncio
import logging

import pytest

from iptv_app.playback import OneStream, friendly_error


class FakeStream:
    def __init__(self, name: str, log: list[str], fail: bool = False) -> None:
        self.name, self.log, self.fail = name, log, fail

    async def release(self) -> None:
        self.log.append(f"release {self.name}")
        if self.fail:
            raise RuntimeError("player crashed")


async def test_previous_stream_released_before_next_starts() -> None:
    log: list[str] = []
    streams = OneStream()

    def starter(name: str, fail: bool = False):
        async def start() -> FakeStream:
            log.append(f"start {name}")
            return FakeStream(name, log, fail)

        return start

    await streams.open(starter("a", fail=True))
    await streams.open(starter("b"))
    await streams.close()
    await streams.close()
    assert log == ["start a", "release a", "start b", "release b"]
    assert streams.current is None


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("HTTP 403 Forbidden", "refused"),
        ("401 Unauthorized", "refused"),
        ("max_connections reached", "refused"),
        ("Max retries exceeded: connection reset", "connect"),
        ("http://xtream.example.invalid/live/demo_user/demo_pass/1.ts: 404", "not available"),
        ("Connection timed out", "connect"),
        (None, "couldn't be played"),
    ],
)
def test_friendly_errors(detail: str | None, expected: str) -> None:
    message = friendly_error(detail)
    assert expected in message
    assert "demo_pass" not in message


def test_refusal_mentions_other_devices_and_expiry() -> None:
    message = friendly_error("403")
    assert "another device" in message.lower() and "expired" in message


def test_errors_are_logged_without_credentials(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        friendly_error("Failed: http://xtream.example.invalid/live/demo_user/demo_pass/1.ts")
    assert caplog.records and "demo_pass" not in caplog.text


async def test_failed_start_leaves_nothing_open() -> None:
    log: list[str] = []
    streams = OneStream()

    async def good() -> FakeStream:
        log.append("start a")
        return FakeStream("a", log)

    async def bad() -> FakeStream:
        raise RuntimeError("no player")

    await streams.open(good)
    with pytest.raises(RuntimeError):
        await streams.open(bad)
    assert log == ["start a", "release a"]
    assert streams.current is None


async def test_overlapping_opens_never_hold_two_streams() -> None:
    log: list[str] = []
    streams = OneStream()

    def starter(name: str):
        async def start() -> FakeStream:
            log.append(f"start {name}")
            await asyncio.sleep(0)  # let the other open() run if it could
            return FakeStream(name, log)

        return start

    await asyncio.gather(streams.open(starter("a")), streams.open(starter("b")))
    assert log == ["start a", "release a", "start b"]
