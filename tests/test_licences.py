"""The licence texts that ship in every installer must exist and say the right things."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_lgpl_text_is_complete() -> None:
    text = (ROOT / "licenses" / "LGPL-2.1.txt").read_text(encoding="utf-8")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "Version 2.1, February 1999" in text
    assert text.rstrip().endswith("That's all there is to it!")


def test_notices_name_the_video_engine_and_point_at_the_licence() -> None:
    text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for needle in ("libmpv", "FFmpeg", "LGPL", "licenses/LGPL-2.1.txt", "replace"):
        assert needle in text


def test_packaging_ships_the_licence_folder() -> None:
    package = (ROOT / "packaging" / "package.sh").read_text(encoding="utf-8")
    assert "THIRD_PARTY_NOTICES.md" in package
    assert "licenses/LGPL-2.1.txt" in package
    assert "Licences" in (ROOT / "packaging" / "macos" / "installer.sh").read_text()
    assert "Licences" in (ROOT / "packaging" / "windows" / "installer.sh").read_text()
