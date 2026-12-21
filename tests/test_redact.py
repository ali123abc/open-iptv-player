import logging

from iptv_core import Credentials
from iptv_core.redact import RedactingFilter, redact


def test_redacts_query_string() -> None:
    url = "http://h:8080/player_api.php?username=alice&password=s3cret&action=x"
    assert redact(url) == "http://h:8080/player_api.php?username=***&password=***&action=x"


def test_redacts_stream_paths() -> None:
    for kind in ("live", "movie", "series", "timeshift"):
        assert redact(f"http://h/{kind}/alice/s3cret/1.ts") == f"http://h/{kind}/***/***/1.ts"


def test_logging_filter() -> None:
    record = logging.LogRecord(
        "t", logging.INFO, __file__, 1, "GET %s", ("http://h/live/a/b/1.ts",), None
    )
    RedactingFilter().filter(record)
    assert record.getMessage() == "GET http://h/live/***/***/1.ts"


def test_credentials_repr_hides_password() -> None:
    assert "s3cret" not in repr(Credentials("http://h", "alice", "s3cret"))
