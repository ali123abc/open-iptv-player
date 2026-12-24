from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import flet as ft
import pytest

from iptv_app.secret_store import SecretStore
from iptv_core import Credentials
from iptv_core.secrets import SecretStoreError


class FakeStorage:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.broken = False

    async def get(self, key: str) -> str | None:
        if self.broken:
            raise RuntimeError("keystore locked")
        return self.data.get(key)

    async def set(self, key: str, value: Any) -> None:
        if self.broken:
            raise RuntimeError("keystore locked")
        self.data[key] = value

    async def remove(self, key: str) -> None:
        if self.broken:
            raise RuntimeError("keystore locked")
        self.data.pop(key, None)


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def creds() -> Credentials:
    return Credentials("http://xtream.example.invalid:8080", "demo_user", "demo_pass")


async def test_account_round_trip(storage: FakeStorage, creds: Credentials) -> None:
    store = SecretStore(storage)
    assert await store.load_credentials() is None
    await store.save_credentials(creds)
    assert await store.load_credentials() == creds
    await store.clear_credentials()
    assert await store.load_credentials() is None
    await store.clear_credentials()  # clearing twice is fine


async def test_guide_url_round_trip(storage: FakeStorage) -> None:
    store = SecretStore(storage)
    url = "https://xtream.example.invalid/xmltv.php?username=demo_user&password=demo_pass"
    await store.save_guide_url(f"  {url} ")
    assert await store.load_guide_url() == url
    await store.save_guide_url("")
    assert await store.load_guide_url() is None


async def test_unreadable_entry_is_ignored(storage: FakeStorage) -> None:
    storage.data["account"] = '{"username": "demo_user"}'
    assert await SecretStore(storage).load_credentials() is None


async def test_storage_failures(storage: FakeStorage, creds: Credentials) -> None:
    store = SecretStore(storage)
    storage.broken = True
    assert await store.load_credentials() is None
    assert await store.load_guide_url() is None
    with pytest.raises(SecretStoreError):
        await store.save_credentials(creds)
    with pytest.raises(SecretStoreError):
        await store.clear_credentials()


@pytest.mark.parametrize(
    ("platform", "uses_keychain"),
    [
        (ft.PagePlatform.WINDOWS, True),
        (ft.PagePlatform.MACOS, True),
        (ft.PagePlatform.ANDROID, False),
        (ft.PagePlatform.ANDROID_TV, False),  # what a Fire TV stick reports
    ],
)
def test_store_chosen_by_platform(platform: ft.PagePlatform, uses_keychain: bool) -> None:
    page = cast(ft.Page, SimpleNamespace(platform=platform))
    assert (SecretStore.for_page(page)._storage is None) is uses_keychain
