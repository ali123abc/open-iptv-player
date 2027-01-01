"""Preferred audio and subtitle languages, turned into libmpv start-up options.

flet-video cannot list a film's tracks or switch audio while it plays, but libmpv picks
tracks at start by language (``alang`` / ``slang``). So the app keeps a preferred language
and hands it over each time a film or episode opens. A file without that language plays
with libmpv's usual choice.
"""

from __future__ import annotations

DEFAULT = ""
"""Leave the choice to the player."""
OFF = "off"
"""Subtitles only: start with none showing."""

# key -> (label, mpv language codes). Files use either the 639-2/B or 639-2/T code.
LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("English", "eng,en"),
    "fr": ("French", "fre,fra,fr"),
    "de": ("German", "ger,deu,de"),
    "es": ("Spanish", "spa,es"),
    "it": ("Italian", "ita,it"),
    "pt": ("Portuguese", "por,pt"),
    "nl": ("Dutch", "dut,nld,nl"),
    "pl": ("Polish", "pol,pl"),
    "tr": ("Turkish", "tur,tr"),
    "ar": ("Arabic", "ara,ar"),
    "ru": ("Russian", "rus,ru"),
    "hi": ("Hindi", "hin,hi"),
    "ur": ("Urdu", "urd,ur"),
}


def is_known(key: str, allow_off: bool = False) -> bool:
    return key == DEFAULT or key in LANGUAGES or (allow_off and key == OFF)


def mpv_language_options(audio: str, subtitles: str) -> dict[str, str]:
    """libmpv properties for the saved choices; unknown or default keys add nothing."""
    options: dict[str, str] = {}
    if audio in LANGUAGES:
        options["alang"] = LANGUAGES[audio][1]
    if subtitles == OFF:
        options["sid"] = "no"
    elif subtitles in LANGUAGES:
        options["slang"] = LANGUAGES[subtitles][1]
    return options
