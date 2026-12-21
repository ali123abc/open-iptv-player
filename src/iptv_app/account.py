"""Sign-in logic kept free of widgets so it can be tested without a window."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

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


async def check_account(creds: Credentials) -> SignInResult:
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
    except XtreamError:
        return SignInResult(
            error="Couldn't reach the server. Check the URL and your internet connection."
        )
    status = (info.user_info.status or "").lower()
    if status and status != "active":
        return SignInResult(error=f"The account is not active (status: {info.user_info.status}).")
    return SignInResult(info=info)
