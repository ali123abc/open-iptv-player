"""A short, safe text Ali can paste into a chat when something goes wrong.

It holds the app version, the system and the last few warnings. Every line goes through
:func:`iptv_core.redact.redact`, so no server address, username or password is ever in it.
"""

from __future__ import annotations

import logging
import platform
import re
from collections import deque

from iptv_core.redact import redact
from iptv_core.version import __version__

_ADDRESS = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://\S+")
_HOST = re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?\b(?:/\S*)?")
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b(?:/\S*)?")
_HOST_PORT = re.compile(r"\b[\w-]+:\d{2,5}\b")
_IPV6 = re.compile(r"\[?[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7}\]?(?::\d+)?", re.IGNORECASE)
_STREAM_PATH = re.compile(r"(?i)/(?:live|movie|series|timeshift)/\S+")
KEEP = 30
MAX_LINE = 300


def scrub(text: str) -> str:
    """Remove credentials AND addresses: this text leaves the machine, so no host or stream id."""
    text = redact(text)
    for pattern in (_ADDRESS, _IPV4, _HOST, _HOST_PORT, _IPV6, _STREAM_PATH):
        text = pattern.sub("<address removed>", text)
    return text


class RecentLog(logging.Handler):
    """Remembers the last few warnings and errors, already redacted."""

    def __init__(self, keep: int = KEEP) -> None:
        super().__init__(level=logging.WARNING)
        self.lines: deque[str] = deque(maxlen=keep)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = scrub(record.getMessage())  # no traceback: it can hold a stream address
        except Exception:  # a broken log call must never break the app
            return
        self.lines.append(f"{record.levelname} {record.name}: {text[:MAX_LINE]}")


def report(lines: list[str] | None = None, version: str = __version__) -> str:
    """The text to copy: version, system and the recent warnings (redacted again)."""
    system = f"{platform.system()} {platform.release()} ({platform.machine()})"
    head = [f"Open IPTV Player {version}", f"System: {system}", "Recent warnings:"]
    body = [scrub(line) for line in (lines or [])] or ["(none)"]
    return "\n".join([*head, *body])
