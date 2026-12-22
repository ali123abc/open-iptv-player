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
    problem = _account_problem(info, clock())
    return SignInResult(error=problem) if problem else SignInResult(info=info)


def _account_problem(info: AccountInfo, now: float) -> str | None:
    """A plain-language reason the account can't be used, though its status says Active."""
    user = info.user_info
    if user.exp_date and user.exp_date <= now:
        when = datetime.fromtimestamp(user.exp_date, UTC).strftime("%d %b %Y")
        return f"The subscription expired on {when}. Renew it with your provider."
    limit = user.max_connections
    if limit and (user.active_cons or 0) >= limit:
        return (
            f"All {limit} connection{'s' if limit != 1 else ''} on this account "
            "are in use. Close the player on other devices and try again."
        )
    return None
