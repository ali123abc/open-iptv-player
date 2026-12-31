"""Save the account in the OS keychain (macOS Keychain, Windows Credential Manager).

The server URL, username, password and guide source are stored together as ONE keychain
entry, read once per launch, so macOS asks for the login password once rather than once
per item. Nothing about the account is ever written to a plain file. See ADR 0006.
"""

from __future__ import annotations

import json
import logging

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from iptv_core.credentials import Credentials

log = logging.getLogger(__name__)

SERVICE = "open-iptv-player"
ENTRY = "account"
# Legacy separate items (older builds), merged into ENTRY on first read: item -> key.
GUIDE_ENTRY = "guide-url"
SCORES_ENTRY = "scores-key"
_LEGACY = {GUIDE_ENTRY: "guide_url", SCORES_ENTRY: "scores_key"}

_cache: dict[str, str] | None = None


class SecretStoreError(Exception):
    """The OS keychain is unavailable or refused the request."""


def _read(*, for_write: bool = False) -> dict[str, str]:
    """The saved entry (read from the keychain once, then kept in memory)."""
    global _cache
    if _cache is not None:
        return _cache
    data: dict[str, str] = {}
    try:
        blob = keyring.get_password(SERVICE, ENTRY)
        legacy = {n: keyring.get_password(SERVICE, n) for n in _LEGACY}
    except KeyringError as exc:
        log.warning("Could not read the system keychain: %s", type(exc).__name__)
        if for_write:  # never write back a partial picture: it would drop the other values
            raise SecretStoreError("Could not read the system keychain") from exc
        return {}  # not cached: try again next time
    if blob is not None:
        try:
            loaded = json.loads(blob)
            data = {k: str(v) for k, v in loaded.items() if v is not None}
        except (ValueError, AttributeError, TypeError):
            log.warning("Ignoring an unreadable saved account entry")
    found = {n: v for n, v in legacy.items() if v}
    if found:
        # Older versions kept these as separate keychain items. Fold them in.
        for name, value in found.items():
            data.setdefault(_LEGACY[name], value)
        try:
            keyring.set_password(SERVICE, ENTRY, json.dumps(data))
            for name in found:
                keyring.delete_password(SERVICE, name)
        except KeyringError as exc:
            log.warning("Could not merge older keychain items: %s", type(exc).__name__)
    _cache = data
    return data


def _write(data: dict[str, str]) -> None:
    global _cache
    try:
        if data:
            keyring.set_password(SERVICE, ENTRY, json.dumps(data))
        else:
            keyring.delete_password(SERVICE, ENTRY)
    except PasswordDeleteError:
        pass  # nothing saved
    except KeyringError as exc:
        raise SecretStoreError("Could not save to the system keychain") from exc
    _cache = data


def save_credentials(creds: Credentials) -> None:
    data = dict(_read(for_write=True))
    data.update(server_url=creds.server_url, username=creds.username, password=creds.password)
    _write(data)


def load_credentials() -> Credentials | None:
    """The saved account, or None if there is none or the keychain can't be read."""
    data = _read()
    try:
        return Credentials(
            server_url=data["server_url"],
            username=data["username"],
            password=data["password"],
        )
    except KeyError:
        return None


def clear_credentials() -> None:
    data = {k: v for k, v in _read(for_write=True).items() if k in ("guide_url", "scores_key")}
    _write(data)


def save_guide_url(url: str) -> None:
    """Keep the guide source in the keychain: its URL often carries the password.

    An empty ``url`` removes it, which turns the guide off.
    """
    data = dict(_read(for_write=True))
    if url.strip():
        data["guide_url"] = url.strip()
    else:
        data.pop("guide_url", None)
    _write(data)


def load_guide_url() -> str | None:
    """The saved guide source, or None when unset or the keychain can't be read."""
    return _read().get("guide_url") or None


def save_scores_key(key: str) -> None:
    """Keep the football-data.org key in the keychain. An empty key removes it."""
    data = dict(_read(for_write=True))
    if key.strip():
        data["scores_key"] = key.strip()
    else:
        data.pop("scores_key", None)
    _write(data)


def load_scores_key() -> str | None:
    return _read().get("scores_key") or None
