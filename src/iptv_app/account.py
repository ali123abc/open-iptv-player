"""Sign-in logic kept free of widgets so it can be tested without a window."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from iptv_core import AuthError, Credentials, XtreamClient, XtreamError
from iptv_core.models import AccountInfo


def normalise_server_url(text: str) -> str:
    """Accept ``host:port`` as typed by users and add ``http://`` when no scheme is given."""
    url = text.strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


def is_plain_http(url: str) -> bool:
    return urlsplit(url).scheme.lower() == "http"


@dataclass(frozen=True)
class SignInResult:
    info: AccountInfo | None = None
    error: str | None = None
    notice: str | None = None  # sign-in worked, but the user should know this


async def check_account(creds: Credentials, clock: Callable[[], float] = time.time) -> SignInResult:
    """Ask the server whether these credentials work, with a message fit for the user."""
    if not creds.server_url or not creds.username or not creds.password:
        return SignInResult(error="Enter the server URL, username and password.")
    if (
        urlsplit(creds.server_url).scheme.lower() not in ("http", "https")
        or not urlsplit(creds.server_url).hostname
    ):
        return SignInResult(error="The server URL doesn't look right. Example: http://host:8080")
    try:
        async with XtreamClient(creds) as client:
            info = await client.account_info()
    except AuthError:
        return SignInResult(error="The username or password was not accepted.")
    except httpx.InvalidURL:
        return SignInResult(error="The server URL doesn't look right. Example: http://host:8080")
    except ValidationError:
        return SignInResult(
            error="The server replied, but not like an Xtream Codes server. Check the URL."
        )
    except XtreamError:
        return SignInResult(
            error="Couldn't reach the server. Check the URL and your internet connection."
        )
    status = (info.user_info.status or "").lower()
    if status and status != "active":
        return SignInResult(error=f"The account is not active (status: {info.user_info.status}).")
    problem = _expiry_problem(info, clock())
    if problem:
        return SignInResult(error=problem)
    return SignInResult(info=info, notice=_connections_notice(info))


def _expiry_problem(info: AccountInfo, now: float) -> str | None:
    """Why the account can't be used although its status says Active."""
    expires = info.user_info.exp_date
    if expires and expires <= now:
        when = datetime.fromtimestamp(expires, UTC).strftime("%d %b %Y")
        return f"The subscription expired on {when}. Renew it with your provider."
    return None


def _connections_notice(info: AccountInfo) -> str | None:
    """A warning, not a block: the provider's count can lag behind a closed stream."""
    limit = info.user_info.max_connections
    if limit and (info.user_info.active_cons or 0) >= limit:
        return (
            f"All {limit} connection{'s' if limit != 1 else ''} on this account look in use, "
            "so playback may not start until another device stops."
        )
    return None
