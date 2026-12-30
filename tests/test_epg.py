from __future__ import annotations

import gzip
import io
from datetime import UTC, datetime
from pathlib import Path

import pytest

from iptv_core import epg
from iptv_core.epg import ChannelMatcher, GuideChannel, Programme, parse_xmltv

GUIDE = (Path(__file__).parent / "fixtures" / "guide.xml").read_bytes()
T18 = datetime(2026, 12, 21, 18, tzinfo=UTC).timestamp()


def items(data: bytes) -> list[GuideChannel | Programme]:
    return list(parse_xmltv(io.BufferedReader(io.BytesIO(data))))


def test_parses_channels_and_programmes() -> None:
    parsed = items(GUIDE)
    channels = [p for p in parsed if isinstance(p, GuideChannel)]
    progs = [p for p in parsed if isinstance(p, Programme)]
    assert channels[1] == GuideChannel("demo-sport", ("Demo Sport", "Demo Sport HD"))
    assert [p.title for p in progs] == ["Evening Demo Bulletin", "Demo Weather", "Demo Match"]
    assert progs[0].start == T18 and progs[0].stop == T18 + 3600
    assert progs[0].description == "Fake headlines." and progs[2].description is None
    assert progs[2].start == T18 + 3600  # 20:00 +0100 is 19:00 UTC


def test_gzip_is_detected_on_any_stream() -> None:
    assert items(gzip.compress(GUIDE)) == items(GUIDE)
    assert list(parse_xmltv(io.BytesIO(gzip.compress(GUIDE)))) == items(GUIDE)


@pytest.mark.parametrize(
    "data",
    [
        b"<tv><programme",  # truncated
        b'<!DOCTYPE tv [<!ENTITY a "x">]><tv>&a;</tv>',  # entities are refused
        b"\x1f\x8bnot really gzip",
        gzip.compress(GUIDE)[:12] + b"\xff" * 40,  # damaged deflate body
        b"",
    ],
)
def test_bad_files_raise_guide_error(data: bytes) -> None:
    with pytest.raises(epg.GuideError):
        items(data)


def test_parse_time_without_offset_is_utc() -> None:
    assert epg.parse_time("20261221180000") == T18
    assert epg.parse_time("20261221180000 +0000") == T18


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("UK | Demo News HD", "demo news"),
        ("[UK] DEMO NEWS FHD", "demo news"),
        ("UK: Demo-News 4K", "demo news"),
        ("Démo News", "demo news"),
        ("Demo News +1", "demo news +1"),
        ("Demo Sport (Backup)", "demo sport"),
        ("|UK| Demo News", "demo news"),
        ("VIP UK | Demo News", "demo news"),
        ("Demo News+1", "demo news +1"),
        ("Demo-News Live", "demo news live"),
    ],
)
def test_normalise_name(name: str, key: str) -> None:
    assert epg.normalise_name(name) == key


def test_matcher_uses_names_ids_and_overrides() -> None:
    channels = [p for p in items(GUIDE) if isinstance(p, GuideChannel)]
    m = epg.ChannelMatcher(channels, overrides={"UK | Odd Name": "demo-sport"})
    assert m.match("UK | Demo News HD") == "demo-news"
    assert m.match("UK | Demo News +1") == "demo-news-plus1"
    assert m.match("DEMO SPORT 4K") == "demo-sport"
    assert m.match("uk | odd name") == "demo-sport"
    assert m.match("Demo Movies") == "demo-movies"  # matched by id alone
    assert m.match("Unknown Channel") is None
    assert len(channels) == 4  # the channel without an id is skipped


def test_whole_name_wins_over_stripped_prefix() -> None:
    m = epg.ChannelMatcher(
        [GuideChannel("cnn-live", ("CNN Live",)), GuideChannel("live", ("Live",))]
    )
    assert m.match("CNN: Live") == "cnn-live"
    assert m.match("UK: Live") == "live"
    assert epg.normalise_name("UK | Demo News HD", strip_prefix=False) == "uk demo news"


def test_the_providers_guide_id_is_tried_before_the_name() -> None:
    matcher = ChannelMatcher(
        [GuideChannel("demo-sport", ("Demo Sport",)), GuideChannel("Demo.News.us", ("Demo News",))],
        {"Overridden": "demo-sport"},
    )
    assert matcher.match("Nothing like it", "demo-sport") == "demo-sport"
    assert matcher.match("Nothing like it", " DEMO.news.US ") == "Demo.News.us"  # case, spaces
    assert matcher.match("Demo News", "no-such-id") == "Demo.News.us"  # unknown id: the name
    assert matcher.match("Nothing like it", "no-such-id") is None
    assert matcher.match("Overridden", "Demo.News.us") == "demo-sport"  # an override still wins
    assert matcher.match("Demo Sport", "") == "demo-sport"  # an empty id is no id


def test_a_plus_one_channel_sharing_its_base_channels_id_keeps_its_own_guide() -> None:
    matcher = ChannelMatcher(
        [
            GuideChannel("Demo.News.us", ("Demo News",)),
            GuideChannel("Demo.News.plus1.us", ("Demo News +1",)),
            GuideChannel("Other.us", ("Other",)),
        ]
    )
    assert matcher.match("UK | Demo News +1", "Demo.News.us") == "Demo.News.plus1.us"
    assert matcher.match("UK | Demo News", "Demo.News.us") == "Demo.News.us"
    # a +1 line whose own id is the +1 guide channel is fine too
    assert matcher.match("Odd name +1", "Demo.News.plus1.us") == "Demo.News.plus1.us"
    # no +1 channel in the guide: better nothing than the base channel an hour out
    assert matcher.match("Other +1", "Other.us") is None


def test_junk_ids_and_untidy_guide_ids() -> None:
    matcher = ChannelMatcher([GuideChannel(" 0 ", ("Zero",)), GuideChannel(" Spaced.id ", ())])
    assert matcher.match("Nothing", "0") is None  # a placeholder, not an id
    assert matcher.match("Nothing", "none") is None
    assert matcher.match("Nothing", "spaced.ID") == " Spaced.id "
