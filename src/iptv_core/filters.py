"""Language filter for movie and series categories. Live TV is never filtered.

Classification reads category *labels*, not character sets. On a typical line the largest
English series category was labelled ``English [ غربية]`` and an English film category
``ENGLISH| 4k [ AR.Sub]`` (Arabic subtitles), while ``INDIA| ENGLISH [Hindi.Dub]`` is
dubbed away from English. A script-based filter gets all three wrong.

Rules run in priority order and the first match wins: dub markers, explicit English
markers, region and language markers, named performers, weak signals, non-Latin labels.
Unmarked categories are kept: showing a few extras beats hiding content silently.
Ported from the earlier prototype's ``catalogue-filter``, with one change: region,
language and performer markers match whole words, so "Indiana Jones" is not Indian.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from iptv_core.models import Category
    from iptv_core.settings import Settings


# Category labels that mean adult-only films. The provider's ``is_adult`` marker is often
# missing, so the name is checked too. Whole words, so "Essex" or "Sussex" never match.
_ADULT_NAME = re.compile(
    r"\b(adults?|xxx|porn\w*|erotic\w*|sex|hentai)\b|\b18\s*\+|\+\s*18\b",
    re.IGNORECASE,
)


def is_adult_category(category: Category) -> bool:
    """True when the provider flags the category as adult or its name says so."""
    return category.is_adult or bool(_ADULT_NAME.search(category.category_name))


class Language(StrEnum):
    ENGLISH = "english"
    OTHER = "other"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Verdict:
    language: Language
    reason: str

    @property
    def keep(self) -> bool:
        return self.language is not Language.OTHER


# Dubbed into another language: the audio is not English, whatever the label says.
DUB_MARKERS = (
    "hindi.dub", "hindi dub", "dub.ar", "ar.dub", "dub arabic", "dub  arabic",
    "arabic dub", "dubbed arabic", "مدبلج",
)  # fmt: skip

# Unambiguous English. Beats a region marker: "ENGLISH| ... [AR.Sub]" is English audio.
# "EN|" and "| EN" must stand alone, so "Kitchen| Shows" is not read as English.
STRONG_ENGLISH = re.compile(r"\benglish|(?<![a-z])en\s*\||\|\s*en(?![a-z])")

# English-leaning only when no region marker contradicts them ("INDIA| Netflix").
WEAK_ENGLISH_MARKERS = (
    "netflix", "documentary", "wwe", "wrestling", "oscars", "disney", "hbo", "marvel",
)  # fmt: skip

# Performer collections of non-English cinema: a name carries no linguistic signal.
NON_ENGLISH_NAMES = (
    "salman khan", "shah rukh khan", "aamir khan", "saif ai khan", "saif ali khan",
    "akshay kumar", "anil kapoor", "ajay devgn", "amitabh bachchan", "emraan hashmi",
    "john abraham", "sanjay dutt", "rhitik roshan", "hrithik roshan", "arjun kapoor",
    "varun dhawan", "ranbir kapoor", "ranveer singh", "sunny deol", "govinda",
    "duraid lahham", "adel emam", "nadia lutfi",
)  # fmt: skip

# Region or language markers meaning non-English audio. Country nouns as well as
# adjectives, plus provider misspellings seen in the wild ("garman", "rusian").
NON_ENGLISH_MARKERS = (
    # South Asia
    "india", "indian", "hindi", "tamil", "telugu", "malayalam", "kannada", "punjabi",
    "bangla", "bengali", "marathi", "gujarati", "bollywood", "pakistan", "urdu",
    # Middle East
    "arabic", "egyptian", "syrian", "saudi", "kuwaiti", "moroccan", "lebanese",
    "emirates", "iraqi", "ramadan", "shahid", "khaleeji", "gulf", "persian", "farsi",
    "iran", "kurdish",
    # Europe and other
    "turkish", "turkey", "french", "francais", "france", "spanish", "espanol", "spain",
    "latino", "german", "garman", "deutsch", "germany", "italian", "italiano", "italy",
    "russian", "rusian", "russia", "polish", "poland", "greek", "greece", "portuguese",
    "brasil", "brazil", "romanian", "romania", "dutch", "netherlands", "nordic",
    "albanian", "albania", "danish", "denmark", "swedish", "sweden", "norwegian",
    "norway", "finnish", "finland", "ukraine", "ukrainian",
    # Asia and Africa
    "asian", "asia", "korean", "korea", "japanese", "japan", "chinese", "china", "anime",
    "philippine", "tagalog", "thai", "thailand", "nigeria", "african", "vietnam",
    "indonesia", "malaysia",
)  # fmt: skip

# Language tags inside otherwise Latin movie titles: "Some Film 2025 (MALAYALAM HD)".
TITLE_LANGUAGE_TAGS = (
    "hindi", "tamil", "telugu", "malayalam", "kannada", "punjabi", "bengali", "marathi",
    "urdu", "bhojpuri", "gujarati", "turkish", "arabic", "persian", "korean", "japanese",
    "chinese", "thai", "spanish", "french", "german", "italian", "russian", "portuguese",
)  # fmt: skip

# Arabic, Devanagari, CJK, kana, Hangul, Cyrillic, Hebrew, Thai.
NON_LATIN = re.compile(
    "[\u0600-\u06ff\u0750-\u077f\u0900-\u097f\u4e00-\u9fff\u3040-\u30ff"
    "\uac00-\ud7af\u0400-\u04ff\u0590-\u05ff\u0e00-\u0e7f]"
)


def _words(words: Iterable[str]) -> re.Pattern[str]:
    """Whole-word match, so "iran" misses "Piranha" and "asia" misses "Fantasia"."""
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b")


_NON_ENGLISH = _words(NON_ENGLISH_MARKERS)
_NAMES = _words(NON_ENGLISH_NAMES)
_TAGS = re.compile(r"[\[(][^\])]*[\])]")
_LATIN_WORD = re.compile(r"[a-z]{3}")
_TITLE_TAGS = [
    (tag, re.compile(rf"[\[(|\-][^)\]|]*\b{tag}\b", re.IGNORECASE)) for tag in TITLE_LANGUAGE_TAGS
]


def _first(haystack: str, needles: Iterable[str]) -> str | None:
    """Substring match: dub markers and weak signals sit inside tags like "Hindi.Dub"."""
    return next((n for n in needles if n in haystack), None)


def classify_category(name: str) -> Verdict:
    """Classify a movie or series category name by its language markers."""
    raw = (name or "").lower()
    if _first(raw, DUB_MARKERS):
        return Verdict(Language.OTHER, "dubbed to another language")
    label = _TAGS.sub(" ", raw)  # [AR.Sub] etc. are subtitle or quality tags
    if STRONG_ENGLISH.search(label):
        return Verdict(Language.ENGLISH, "marked English")
    if hit := _NON_ENGLISH.search(label):
        return Verdict(Language.OTHER, f"marked {hit.group(1)}")
    if who := _NAMES.search(label):
        return Verdict(Language.OTHER, f"{who.group(1)}: non-English cinema")
    if _first(label, WEAK_ENGLISH_MARKERS):
        return Verdict(Language.ENGLISH, "English-leaning label")
    if NON_LATIN.search(label) and not _LATIN_WORD.search(label):
        return Verdict(Language.OTHER, "non-Latin label")
    return Verdict(Language.UNKNOWN, "no language marker")


def classify_title(name: str) -> Verdict:
    """Classify one title, for non-English films inside mixed categories.

    Tags count only inside brackets or after a separator, so "The French Dispatch" stays.
    """
    if NON_LATIN.search(name or ""):
        return Verdict(Language.OTHER, "non-Latin title")
    for tag, pattern in _TITLE_TAGS:
        if pattern.search(name or ""):
            return Verdict(Language.OTHER, f"tagged {tag}")
    return Verdict(Language.UNKNOWN, "no language tag")


@dataclass(frozen=True)
class CatalogueFilter:
    """User-configurable filter. Overrides are case-insensitive substrings and beat rules."""

    enabled: bool = True
    always_include: Sequence[str] = field(default_factory=tuple)
    always_exclude: Sequence[str] = field(default_factory=tuple)

    @classmethod
    def from_settings(cls, settings: Settings) -> CatalogueFilter:
        return cls(
            enabled=settings.language_filter != "off",
            always_include=tuple(settings.always_include),
            always_exclude=tuple(settings.always_exclude),
        )

    def category_allowed(self, name: str) -> bool:
        if not self.enabled:
            return True
        raw = (name or "").lower()
        if any(s.lower() in raw for s in self.always_exclude if s):
            return False
        if any(s.lower() in raw for s in self.always_include if s):
            return True
        return classify_category(name).keep

    def title_allowed(self, name: str) -> bool:
        return not self.enabled or classify_title(name).keep

    def filter_categories(self, categories: Iterable[Category]) -> list[Category]:
        """Movie or series categories to show. Never pass live categories here."""
        return [c for c in categories if self.category_allowed(c.category_name)]
