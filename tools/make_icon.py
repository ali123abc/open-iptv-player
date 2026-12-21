"""Draws the app icon (Late Show colours): `uv run --with pillow python tools/make_icon.py`.

A peach round screen with antenna and a play triangle on a dark plum tile.
Original artwork, MIT licensed.
Writes src/assets/icon.png (1024 px) and splash.png, which `flet build` picks up.
"""

from pathlib import Path

from PIL import Image, ImageDraw

PLUM, DEEP, PEACH = "#1C1220", "#150D18", "#FFB199"
OUT = Path(__file__).resolve().parent.parent / "src" / "assets"
S = 4096  # draw large, then shrink for smooth edges


def icon() -> Image.Image:
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.22), fill=PLUM)
    # rabbit-ear antenna
    w = int(S * 0.04)
    d.line([(S * 0.50, S * 0.40), (S * 0.32, S * 0.15)], fill=PEACH, width=w)
    d.line([(S * 0.50, S * 0.40), (S * 0.68, S * 0.15)], fill=PEACH, width=w)
    for x in (0.32, 0.68):
        d.ellipse((S * x - w, S * 0.15 - w, S * x + w, S * 0.15 + w), fill=PEACH)
    # round screen with a play triangle cut out
    d.ellipse((S * 0.20, S * 0.34, S * 0.80, S * 0.94), fill=PEACH)
    d.polygon([(S * 0.44, S * 0.50), (S * 0.44, S * 0.78), (S * 0.67, S * 0.64)], fill=PLUM)
    return im.resize((1024, 1024), Image.Resampling.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = icon()
    big.save(OUT / "icon.png")
    splash = Image.new("RGBA", (1024, 1024), PLUM)
    splash.alpha_composite(big.resize((512, 512), Image.Resampling.LANCZOS), (256, 256))
    splash.save(OUT / "splash.png")


if __name__ == "__main__":
    main()
