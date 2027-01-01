from __future__ import annotations

import logging

from iptv_core.diagnostics import MAX_LINE, RecentLog, report, scrub


def _logger(handler: RecentLog) -> logging.Logger:
    log = logging.getLogger("iptv_test.diagnostics")
    log.handlers = [handler]
    log.setLevel(logging.DEBUG)
    log.propagate = False
    return log


def test_urls_in_log_lines_are_redacted() -> None:
    handler = RecentLog()
    log = _logger(handler)
    url = "https://xtream.example.invalid/live/demo_user/demo_pass/7.ts?username=demo_user&password=demo_pass"
    log.warning("Could not open %s", url)
    text = report(list(handler.lines))
    assert "demo_user" not in text and "demo_pass" not in text
    assert "Could not open" in text and "Open IPTV Player" in text


def test_only_warnings_are_kept_and_only_the_last_few() -> None:
    handler = RecentLog(keep=3)
    log = _logger(handler)
    log.info("not kept")
    for i in range(5):
        log.warning("problem %d", i)
    kept = [line.split(": ")[-1] for line in handler.lines]
    assert kept == ["problem 2", "problem 3", "problem 4"]


def test_long_lines_are_cut_and_empty_reports_say_none() -> None:
    handler = RecentLog()
    _logger(handler).error("x" * 1000)
    assert max(len(line) for line in handler.lines) < MAX_LINE + 60
    assert report([]).endswith("(none)")


def test_a_failing_format_never_raises() -> None:
    handler = RecentLog()
    log = _logger(handler)
    log.warning("%d", "not a number")  # bad format arguments
    assert not handler.lines


def test_addresses_are_removed_not_just_passwords() -> None:
    handler = RecentLog()
    log = _logger(handler)
    log.warning("open https://xtream.example.invalid:8080/live/demo_user/demo_pass/7.ts failed")
    log.warning("Cannot connect to xtream.example.invalid:8080 or 10.1.2.3:8080")
    log.warning("GET /live/demo_user/demo_pass/7.ts gave 404")
    text = report(list(handler.lines))
    for leaked in ("xtream.example.invalid", "7.ts", "10.1.2.3", "demo_user", "demo_pass"):
        assert leaked not in text
    assert "failed" in text and "404" in text  # the useful words stay


def test_report_scrubs_raw_lines_it_is_given() -> None:
    raw = "bad https://xtream.example.invalid/x?password=demo_pass"
    assert "xtream.example.invalid" not in report([raw]) and "demo_pass" not in scrub(raw)


def test_single_word_hosts_with_a_port_and_ipv6_are_removed() -> None:
    text = scrub("Cannot connect to myserver:8080 and [2001:db8::1]:8080, code 503")
    assert "myserver" not in text and "2001" not in text and "503" in text
