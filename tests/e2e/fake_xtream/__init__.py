"""A fake Xtream Codes server for end-to-end tests. Made-up data only, no real provider."""

from fake_xtream.server import (
    DEMO_PASSWORD,
    DEMO_USER,
    SERVER_HOST,
    FakeXtreamServer,
    Quirks,
)

__all__ = ["DEMO_PASSWORD", "DEMO_USER", "SERVER_HOST", "FakeXtreamServer", "Quirks"]
