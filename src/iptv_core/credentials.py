"""Xtream account credentials.

Credentials are stored in the OS keychain (see ``iptv_core.secrets``) and must never be
written to disk in plain text, logged, or placed in fixtures.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Credentials:
    server_url: str
    username: str
    password: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "server_url", self.server_url.rstrip("/"))

    def __repr__(self) -> str:  # never leak the password through repr/logging
        return f"Credentials(server_url={self.server_url!r}, username='***', password='***')"
