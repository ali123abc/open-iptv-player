"""Guide data from an external XMLTV file, matched to provider channels by name.

XMLTV files are large and untrusted: parsing is streamed (memory stays flat) and uses
``defusedxml``. Guide data never blocks playback (rule 6): callers treat any
``GuideError`` as "no guide".
"""

from __future__ import annotations

import gzip
import io
import re
import unicodedata
import zlib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import IO, Any, cast
from xml.etree.ElementTree import Element

from defusedxml.ElementTree import iterparse


@dataclass(frozen=True)
class GuideChannel:
    id: str
    names: tuple[str, ...]


@dataclass(frozen=True)
class Programme:
    channel_id: str
    start: float  # Unix time
    stop: float
    title: str
    description: str | None = None


class GuideError(Exception):
    """The guide file could not be read."""


def open_maybe_gzip(raw: IO[bytes]) -> IO[bytes]:
    """Return a reader that transparently un-gzips ``raw`` when it is gzip data."""
    head = raw.read(2)
    rest = cast(IO[bytes], io.BufferedReader(_Prefixed(head, raw)))
    return cast(IO[bytes], gzip.GzipFile(fileobj=rest)) if head == b"\x1f\x8b" else rest


class _Prefixed(io.RawIOBase):
    """Puts already-read bytes back in front of a stream, for any stream type."""

    def __init__(self, head: bytes, rest: IO[bytes]) -> None:
        self._head, self._rest = head, rest

    def readable(self) -> bool:  # required by io.BufferedReader
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._head or self._rest.read(len(buffer))
        self._head = b""
        buffer[: len(data)] = data
        return len(data)


def parse_time(text: str) -> float:
    """XMLTV time, ``YYYYmmddHHMMSS +ZZZZ``. A missing offset means UTC."""
    stamp, _, offset = text.strip().partition(" ")
    parsed = datetime.strptime(stamp[:14].ljust(14, "0") + (offset.strip() or "+0000"), _FMT)
    return parsed.timestamp()


_FMT = "%Y%m%d%H%M%S%z"


def parse_xmltv(source: IO[bytes]) -> Iterator[GuideChannel | Programme]:
    """Stream channels and programmes from an XMLTV file (plain or gzip).

    Programmes with missing or unreadable times are skipped, not fatal.
    """
    root = None
    try:
        for event, elem in iterparse(open_maybe_gzip(source), events=("start", "end")):
            if event == "start":
                root = elem if root is None else root
                continue
            if elem.tag == "channel":
                texts = (n.text or "" for n in elem.findall("display-name"))
                names = tuple(t.strip() for t in texts if t.strip())
                channel_id = elem.get("id")
                if channel_id:
                    yield GuideChannel(channel_id, names)
            elif elem.tag == "programme":
                programme = _programme(elem)
                if programme is not None:
                    yield programme
            if elem.tag in ("channel", "programme") and root is not None:
                root.clear()  # drop finished elements so memory stays flat
    except (OSError, EOFError, SyntaxError, ValueError, zlib.error) as exc:
        # ParseError is a SyntaxError; defusedxml's refusals are ValueErrors.
        raise GuideError(f"Guide file unreadable: {type(exc).__name__}") from exc


def _programme(elem: Element) -> Programme | None:
    channel, start, stop = elem.get("channel"), elem.get("start"), elem.get("stop")
    title_el = elem.find("title")
    title = (title_el.text or "").strip() if title_el is not None else ""
    if not (channel and start and stop and title):
        return None
    try:
        begin, end = parse_time(start), parse_time(stop)
    except ValueError:
        return None
    desc_el = elem.find("desc")
    desc = ((desc_el.text or "").strip() or None) if desc_el is not None else None
    return Programme(channel, begin, end, title, desc)


# ---- Channel name matching ----------------------------------------------------------

# "UK | ", "UK: ", "[UK] ", "|UK| ", "UK - ", "VIP UK | ": country or group prefixes.
_PREFIX = re.compile(
    r"^\s*(\[[^\]]{1,12}\]|\|[^|]{1,12}\||(\w{2,4}\s+)?\w{2,4}\s*[|:★]|\w{2,4}\s+-\s)\s*",
    re.IGNORECASE,
)
_QUALITY = re.compile(
    r"\b(uhd|fhd|hd|sd|4k|8k|hevc|h\.?26[45]|1080p?|720p?|50fps|60fps|raw|backup)\b",
    re.IGNORECASE,
)
_NO_ID = {"", "0", "-", "none", "null", "n/a", "na"}  # what lines send for no guide id
_NON_WORD = re.compile(r"[^\w+]+")


def normalise_name(name: str, *, strip_prefix: bool = True) -> str:
    """Reduce a channel name to a matching key: ``"UK | BBC One HD"`` -> ``"bbc one"``.

    Keeps ``+1`` so timeshift channels stay distinct.
    """
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = _PREFIX.sub("", text) if strip_prefix else text
    text = _QUALITY.sub(" ", text)
    text = _NON_WORD.sub(" ", text.lower().replace("+", " +"))
    return " ".join(text.replace("_", " ").split())


class ChannelMatcher:
    """Finds the XMLTV channel for a provider channel.

    ``overrides`` maps a provider channel name (any case) to an XMLTV channel id and wins
    over automatic matching.
    """

    def __init__(
        self,
        channels: Iterable[GuideChannel],
        overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._by_key: dict[str, str] = {}
        self._ids: dict[str, str] = {}  # guide channel ids, by lower case
        self._shifted: set[str] = set()  # ids of "+1" style guide channels
        for channel in channels:
            if any("+" in normalise_name(n) for n in (*channel.names, channel.id)):
                self._shifted.add(channel.id)
            self._ids.setdefault(channel.id.strip().casefold(), channel.id)
            for name in (*channel.names, channel.id.rsplit(".", 1)[0]):
                key = normalise_name(name)
                if key:
                    self._by_key.setdefault(key, channel.id)
        self._overrides = {k.casefold(): v for k, v in (overrides or {}).items()}

    def match(self, provider_name: str, epg_id: str | None = None) -> str | None:
        """The guide channel for a provider channel.

        An override wins, then the guide id the provider gives the channel (the Xtream
        ``epg_channel_id``), then the name.
        """
        override = self._overrides.get(provider_name.casefold())
        if override:
            return override
        # A "+1" channel often shares its base channel's id: its name tells them apart.
        timeshift = "+" in normalise_name(provider_name)
        by_id = None
        if epg_id and epg_id.strip().casefold() not in _NO_ID:
            by_id = self._ids.get(epg_id.strip().casefold())
        if by_id and not timeshift:
            return by_id
        by_name = self._by_name(provider_name)
        if by_name:
            return by_name
        # Only a shared id that names a "+1" channel itself may stand in for the name.
        return by_id if by_id in self._shifted else None

    def _by_name(self, provider_name: str) -> str | None:
        # The whole name first, so "CNN: Live" is not cut to "live" when CNN is listed.
        whole = self._by_key.get(normalise_name(provider_name, strip_prefix=False))
        return whole or self._by_key.get(normalise_name(provider_name))
