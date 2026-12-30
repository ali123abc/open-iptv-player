"""Save the account in the OS keychain (macOS Keychain, Windows Credential Manager).

The server URL, username and password are stored together as one keychain entry, so
nothing about the account is ever written to a plain file. See ADR 0006.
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


class SecretStoreError(Exception):
    """The OS keychain is unavailable or refused the request."""


def save_credentials(creds: Credentials) -> None:
    blob = json.dumps(
        {"server_url": creds.server_url, "username": creds.username, "password": creds.password}
    )
    try:
        keyring.set_password(SERVICE, ENTRY, blob)
    except KeyringError as exc:
        raise SecretStoreError("Could not save the account in the system keychain") from exc


def load_credentials() -> Credentials | None:
    """The saved account, or None if there is none or the keychain can't be read."""
    try:
        blob = keyring.get_password(SERVICE, ENTRY)
    except KeyringError as exc:
        log.warning("Could not read the system keychain: %s", type(exc).__name__)
        return None
    if blob is None:
        return None
    try:
        data = json.loads(blob)
        return Credentials(
            server_url=str(data["server_url"]),
            username=str(data["username"]),
            password=str(data["password"]),
        )
    except (ValueError, KeyError, TypeError):
        log.warning("Ignoring an unreadable saved account entry")
        return None


def clear_credentials() -> None:
    try:
        keyring.delete_password(SERVICE, ENTRY)
    except PasswordDeleteError:
        pass  # nothing saved
    except KeyringError as exc:
        raise SecretStoreError("Could not remove the account from the system keychain") from exc


GUIDE_ENTRY = "guide-url"


def save_guide_url(url: str) -> None:
    """Keep the guide source in the keychain: its URL often carries the password.

    An empty ``url`` removes it, which turns the guide off.
    """
    try:
        if url.strip():
            keyring.set_password(SERVICE, GUIDE_ENTRY, url.strip())
        else:
            keyring.delete_password(SERVICE, GUIDE_ENTRY)
    except PasswordDeleteError:
        pass  # nothing saved
    except KeyringError as exc:
        raise SecretStoreError("Could not save the guide source in the system keychain") from exc


def load_guide_url() -> str | None:
    """The saved guide source, or None when unset or the keychain can't be read."""
    try:
        return keyring.get_password(SERVICE, GUIDE_ENTRY) or None
    except KeyringError as exc:
        log.warning("Could not read the system keychain: %s", type(exc).__name__)
        return None


SCORES_ENTRY = "scores-key"


def save_scores_key(key: str) -> None:
    """Keep the football-data.org key in the keychain. An empty key removes it."""
    try:
        if key.strip():
            keyring.set_password(SERVICE, SCORES_ENTRY, key.strip())
        else:
            keyring.delete_password(SERVICE, SCORES_ENTRY)
    except PasswordDeleteError:
        pass  # nothing saved
    except KeyringError as exc:
        raise SecretStoreError("Could not save the scores key in the system keychain") from exc


def load_scores_key() -> str | None:
    try:
        return keyring.get_password(SERVICE, SCORES_ENTRY) or None
    except KeyringError as exc:
        log.warning("Could not read the system keychain: %s", type(exc).__name__)
        return None
