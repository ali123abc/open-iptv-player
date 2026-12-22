from iptv_app.web import passcode_ok


def test_passcode_matches_only_exactly() -> None:
    assert passcode_ok("1234", "1234")
    assert not passcode_ok("12345", "1234")
    assert not passcode_ok("", "")
