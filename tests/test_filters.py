"""Language filter rules, driven by category names seen in the earlier prototype."""

from __future__ import annotations

import pytest

from iptv_core.filters import CatalogueFilter, Language, classify_category, classify_title
from iptv_core.models import Category
from iptv_core.settings import Settings

E, X, U = Language.ENGLISH, Language.OTHER, Language.UNKNOWN


@pytest.mark.parametrize(
    ("name", "language", "reason"),
    [
        # Labels a character-set filter would get wrong.
        ("English [ غربية]", E, "marked English"),
        ("ENGLISH| 4k [ AR.Sub]", E, "marked English"),
        ("NETFLIX [ نيت فليكس]", E, "English-leaning label"),
        ("INDIA| ENGLISH [Hindi.Dub]", X, "dubbed to another language"),
        ("INDIA| Netflix", X, "marked india"),
        # Dub markers beat everything.
        ("Turkish Dub Arabic", X, "dubbed to another language"),
        ("Cartoons مدبلج", X, "dubbed to another language"),
        # Explicit English markers.
        ("EN| Action", E, "marked English"),
        ("Kids | EN", E, "marked English"),
        # Subtitle tags are stripped, so the region inside them does not count.
        ("Italy [AR.Sub]", X, "marked italy"),
        ("Action [Hindi]", U, "no language marker"),
        # Region and language markers, misspellings included.
        ("GARMAN Movies", X, "marked garman"),
        ("Bollywood 2024", X, "marked bollywood"),
        ("K-Drama Korea", X, "marked korea"),
        # Whole words only: no false hits inside other words.
        ("Piranha Collection", U, "no language marker"),
        ("Indiana Jones", U, "no language marker"),
        ("Fantasia", U, "no language marker"),
        ("Kitchen| Shows", U, "no language marker"),
        ("Ukrainian Cinema", X, "marked ukrainian"),
        ("4K أفلام", X, "non-Latin label"),
        # Named performers.
        ("Salman Khan Collection", X, "salman khan: non-English cinema"),
        # Weak signals only when no region contradicts them.
        ("Documentary", E, "English-leaning label"),
        ("Disney+ Movies", E, "English-leaning label"),
        # No Latin word at all.
        ("أفلام عربية", X, "non-Latin label"),
        # Unmarked is kept.
        ("Action", U, "no language marker"),
        ("Tom Hanks Collection", U, "no language marker"),
        ("", U, "no language marker"),
    ],
)
def test_classify_category(name: str, language: Language, reason: str) -> None:
    verdict = classify_category(name)
    assert (verdict.language, verdict.reason) == (language, reason)
    assert verdict.keep is (language is not X)


@pytest.mark.parametrize(
    ("title", "keep"),
    [
        ("Kishkindhapuri 2025 (MALAYALAM HD)", False),
        ("Some Film | Tamil", False),
        ("Demo Film - Hindi Dubbed", False),
        ("The French Dispatch", True),
        ("Tamil Nadu Story", True),
        ("Демо фильм", False),
        ("Demo Film (2024)", True),
        ("", True),
        ("한국 영화", False),
        ("演示电影", False),
        ("डेमो फिल्म", False),
    ],
)
def test_classify_title(title: str, keep: bool) -> None:
    assert classify_title(title).keep is keep


def _cats(*names: str) -> list[Category]:
    return [Category(category_id=str(i), category_name=n) for i, n in enumerate(names)]


def test_filter_categories_keeps_english_and_unmarked() -> None:
    cats = _cats("ENGLISH| Action", "INDIA| Netflix", "Action", "Turkish")
    kept = CatalogueFilter().filter_categories(cats)
    assert [c.category_name for c in kept] == ["ENGLISH| Action", "Action"]


def test_overrides_beat_rules_and_exclude_beats_include() -> None:
    f = CatalogueFilter(always_include=["TURKISH"], always_exclude=["concerts", "turkish drama"])
    assert f.category_allowed("Turkish Movies")
    assert not f.category_allowed("ENGLISH| Concerts")
    assert not f.category_allowed("Turkish Drama")


def test_filter_on_checks_titles_and_ignores_empty_overrides() -> None:
    f = CatalogueFilter(always_include=[""], always_exclude=[""])
    assert not f.title_allowed("Film (HINDI)")
    assert f.category_allowed("Action")
    assert not f.category_allowed("Turkish")


def test_mode_off_disables_filtering() -> None:
    f = CatalogueFilter(enabled=False, always_exclude=["action"])
    assert f.category_allowed("INDIA| Hindi") and f.category_allowed("Action")
    assert f.title_allowed("Film (HINDI)")


def test_from_settings() -> None:
    s = Settings(language_filter="off", always_include=["x"], always_exclude=["y"])
    f = CatalogueFilter.from_settings(s)
    assert (f.enabled, tuple(f.always_include), tuple(f.always_exclude)) == (False, ("x",), ("y",))
    assert CatalogueFilter.from_settings(Settings()).enabled
