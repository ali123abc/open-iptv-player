"""Where this device keeps the account and the guide address (ADR 0016).

Windows and macOS use the OS keychain through ``iptv_core.secrets``. Android has no
keychain for ``keyring`` to use, so there the same values go in the Android Keystore
through Flet's secure storage.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

import flet as ft

from iptv_core import Credentials
from iptv_core import secrets as keychain
from iptv_core.secrets import SecretStoreError

log = logging.getLogger(__name__)

ACCOUNT_KEY = "account"
GUIDE_KEY = "guide-url"


class Storage(Protocol):
    """The part of ``flet_secure_storage.SecureStorage`` that is used here."""

    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: Any) -> None: ...
    async def remove(self, key: str) -> None: ...


class SecretStore:
    def __init__(self, storage: Storage | None = None) -> None:
        self._storage = storage

    @classmethod
    def for_page(cls, page: ft.Page) -> SecretStore:
        """Secure storage on Android, the OS keychain everywhere else."""
        # A Fire TV stick reports ANDROID_TV, a phone or tablet ANDROID.
        if getattr(page, "platform", None) not in (
            ft.PagePlatform.ANDROID,
            ft.PagePlatform.ANDROID_TV,
        ):
            return cls()
        import flet_secure_storage as fss

        return cls(fss.SecureStorage())

    async def load_credentials(self) -> Credentials | None:
        if self._storage is None:
            return await asyncio.to_thread(keychain.load_credentials)
        blob = await self._read(ACCOUNT_KEY)
        return None if blob is None else keychain.decode_account(blob)

    async def save_credentials(self, creds: Credentials) -> None:
        if self._storage is None:
            await asyncio.to_thread(keychain.save_credentials, creds)
        else:
            await self._write(ACCOUNT_KEY, keychain.encode_account(creds))

    async def clear_credentials(self) -> None:
        if self._storage is None:
            await asyncio.to_thread(keychain.clear_credentials)
        else:
            await self._write(ACCOUNT_KEY, "")

    async def load_guide_url(self) -> str | None:
        if self._storage is None:
            return await asyncio.to_thread(keychain.load_guide_url)
        return await self._read(GUIDE_KEY) or None

    async def save_guide_url(self, url: str) -> None:
        if self._storage is None:
            await asyncio.to_thread(keychain.save_guide_url, url)
        else:
            await self._write(GUIDE_KEY, url.strip())

    async def _read(self, key: str) -> str | None:
        assert self._storage is not None
        try:
            return await self._storage.get(key) or None
        except Exception as exc:  # the platform side can fail in many ways
            log.warning("Could not read the secure storage: %s", type(exc).__name__)
            return None

    async def _write(self, key: str, value: str) -> None:
        """An empty value removes the entry."""
        assert self._storage is not None
        try:
            if value:
                await self._storage.set(key, value)
            else:
                await self._storage.remove(key)
        except Exception as exc:
            raise SecretStoreError("Could not write the secure storage") from exc
