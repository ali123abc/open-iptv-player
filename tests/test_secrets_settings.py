from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

from iptv_core import Credentials, secrets
from iptv_core.secrets import (
    SERVICE,
    SecretStoreError,
    clear_credentials,
    load_credentials,
    load_guide_url,
    load_scores_key,
    save_credentials,
    save_guide_url,
    save_scores_key,
)
from iptv_core.settings import Settings, load_settings, save_settings


class MemoryKeyring(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}
        self.broken = False

    def _check(self) -> None:
        if self.broken:
            raise KeyringError("locked")

    def get_password(self, service: str, username: str) -> str | None:
        self._check()
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._check()
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._check()
        if self.store.pop((service, username), None) is None:
            raise PasswordDeleteError("missing")


@pytest.fixture
def ring() -> Iterator[MemoryKeyring]:
    previous = keyring.get_keyring()
    fake = MemoryKeyring()
    keyring.set_keyring(fake)
    secrets._cache = None
    yield fake
    secrets._cache = None
    keyring.set_keyring(previous)


def test_credentials_round_trip(ring: MemoryKeyring, creds: Credentials) -> None:
    assert load_credentials() is None
    save_credentials(creds)
    assert load_credentials() == creds
    assert [k[0] for k in ring.store] == [SERVICE]
    clear_credentials()
    assert load_credentials() is None
    clear_credentials()  # clearing twice is fine


def test_unreadable_entry_is_ignored(ring: MemoryKeyring) -> None:
    ring.store[(SERVICE, "account")] = json.dumps({"username": "demo_user"})
    assert load_credentials() is None


def test_keychain_failures(ring: MemoryKeyring, creds: Credentials) -> None:
    ring.broken = True
    assert load_credentials() is None
    with pytest.raises(SecretStoreError):
        save_credentials(creds)
    with pytest.raises(SecretStoreError):
        clear_credentials()


def test_settings_defaults_and_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "settings.json"
    assert load_settings(path) == Settings()
    s = Settings(live_format="m3u8", always_exclude=["kids"], last_category={"live": "7"})
    save_settings(s, path)
    assert load_settings(path) == s
    assert "password" not in path.read_text(encoding="utf-8")


def test_bad_settings_fall_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_settings(path) == Settings()
    path.write_text('{"live_format": "flv", "extra": 1}', encoding="utf-8")
    assert load_settings(path) == Settings()


def test_guide_url_round_trip_and_failures(ring: MemoryKeyring) -> None:
    url = "https://xtream.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
    assert load_guide_url() is None
    save_guide_url(f"  {url} ")
    assert load_guide_url() == url
    save_guide_url("")
    assert load_guide_url() is None
    save_guide_url("")  # clearing twice is fine
    ring.broken = True
    assert load_guide_url() is None
    with pytest.raises(SecretStoreError):
        save_guide_url(url)


def test_an_older_settings_file_without_autoplay_defaults_to_on(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"theme": "signal"}', encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.autoplay_next is True and loaded.theme == "signal"


def test_account_and_guide_share_one_keychain_item(ring: MemoryKeyring, creds: Credentials) -> None:
    save_credentials(creds)
    save_guide_url("https://xtream.example.invalid/guide.xml")
    assert list(ring.store) == [(SERVICE, "account")]
    clear_credentials()
    assert load_credentials() is None
    assert load_guide_url() == "https://xtream.example.invalid/guide.xml"


def test_keychain_is_read_once_per_launch(ring: MemoryKeyring, creds: Credentials) -> None:
    save_credentials(creds)
    secrets._cache = None  # a fresh launch
    reads: list[str] = []
    original = ring.get_password
    ring.get_password = lambda s, u: (reads.append(u), original(s, u))[1]  # type: ignore[method-assign]
    load_credentials()
    load_guide_url()
    load_credentials()
    assert reads == ["account", "guide-url", "scores-key"]  # the second item is only the one-off legacy check


def test_old_separate_guide_item_is_merged(ring: MemoryKeyring, creds: Credentials) -> None:
    ring.store[(SERVICE, "account")] = json.dumps(
        {"server_url": creds.server_url, "username": creds.username, "password": creds.password}
    )
    ring.store[(SERVICE, "guide-url")] = "https://xtream.example.invalid/old.xml"
    assert load_credentials() == creds
    assert load_guide_url() == "https://xtream.example.invalid/old.xml"
    assert (SERVICE, "guide-url") not in ring.store
    assert "old.xml" in ring.store[(SERVICE, "account")]


def test_failed_read_keeps_guide_source(ring: MemoryKeyring, creds: Credentials) -> None:
    save_credentials(creds)
    save_guide_url("https://xtream.example.invalid/guide.xml")
    secrets._cache = None
    ring.broken = True
    assert load_credentials() is None
    with pytest.raises(SecretStoreError):
        save_credentials(creds)
    ring.broken = False
    assert load_guide_url() == "https://xtream.example.invalid/guide.xml"
    assert load_credentials() == creds


def test_scores_key_shares_the_item_and_old_item_is_merged(ring: MemoryKeyring) -> None:
    assert load_scores_key() is None
    save_scores_key("  demo_key \n")
    assert list(ring.store) == [(SERVICE, "account")]
    assert load_scores_key() == "demo_key"
    save_scores_key("  ")
    assert load_scores_key() is None
    ring.store[(SERVICE, "scores-key")] = "old_key"
    secrets._cache = None
    assert load_scores_key() == "old_key"
    assert (SERVICE, "scores-key") not in ring.store
