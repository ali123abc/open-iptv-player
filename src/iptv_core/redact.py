"""Masking of credentials in URLs and log records.

Xtream puts the username and password in every stream URL
(``/live/<user>/<pass>/<id>.ts``) and in API query strings, so anything that might be
logged has to pass through :func:`redact`.
"""

from __future__ import annotations

import logging
import re

_QUERY = re.compile(r"(?i)\b(username|password)=([^&\s#]+)")
_PATH = re.compile(r"/(live|movie|series|timeshift)/([^/\s]+)/([^/\s]+)/")


def redact(text: str) -> str:
    """Return ``text`` with Xtream usernames and passwords replaced by ``***``."""
    text = _QUERY.sub(lambda m: f"{m.group(1)}=***", text)
    return _PATH.sub(lambda m: f"/{m.group(1)}/***/***/", text)


class RedactingFilter(logging.Filter):
    """Logging filter that redacts credentials from every record's message."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        return True
