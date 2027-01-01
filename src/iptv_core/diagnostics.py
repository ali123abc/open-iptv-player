"""A short, safe text Ali can paste into a chat when something goes wrong.

It holds the app version, the system and the last few warnings. Every line goes through
:func:`iptv_core.redact.redact`, so no server address, username or password is ever in it.
"""

from __future__ import annotations

import logging
import platform
from collections import deque

from iptv_core.redact import redact
from iptv_core.version import __version__

KEEP = 30
MAX_LINE = 300


class RecentLog(logging.Handler):
    """Remembers the last few warnings and errors, already redacted."""

    def __init__(self, keep: int = KEEP) -> None:
        super().__init__(level=logging.WARNING)
        self.lines: deque[str] = deque(maxlen=keep)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = redact(record.getMessage())  # no traceback: it can hold a stream address
        except Exception:  # a broken log call must never break the app
            return
        self.lines.append(f"{record.levelname} {record.name}: {text[:MAX_LINE]}")


def report(lines: list[str] | None = None, version: str = __version__) -> str:
    """The text to copy: version, system and the recent warnings (redacted again)."""
    system = f"{platform.system()} {platform.release()} ({platform.machine()})"
    head = [f"Open IPTV Player {version}", f"System: {system}", "Recent warnings:"]
    body = [redact(line) for line in (lines or [])] or ["(none)"]
    return "\n".join([*head, *body])
