"""UI-free core for Open IPTV Player: Xtream Codes client, models, cache and filters.

Rule: nothing in this package may import flet or anything from ``iptv_app``.
"""

from iptv_core.cache import Catalogue
from iptv_core.client import AuthError, XtreamClient, XtreamError
from iptv_core.credentials import Credentials

__all__ = ["AuthError", "Catalogue", "Credentials", "XtreamClient", "XtreamError"]
