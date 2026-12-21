"""Drives the app with TV remote keys only, saving a screenshot after each step.

Screenshots are also printed as base64 JPEGs, so they can be read from the job log.
"""

from __future__ import annotations

import base64
import subprocess
import sys
import time
from pathlib import Path

SHOTS = Path("shots")


def adb(*args: str, check: bool = True) -> str:
    done = subprocess.run(["adb", *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        sys.exit(f"adb {args} failed: {done.stdout}{done.stderr}")
    return done.stdout


def keys(*names: str, gap: float = 0.6) -> None:
    for name in names:
        adb("shell", "input", "keyevent", f"KEYCODE_{name}")
        time.sleep(gap)


def text(value: str) -> None:
    adb("shell", "input", "text", value)
    time.sleep(1)


def shot(name: str, wait: float = 1.5) -> None:
    time.sleep(wait)
    index = len(list(SHOTS.glob("*.png"))) + 1
    png = SHOTS / f"{index:02d}-{name}.png"
    png.write_bytes(
        subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout
    )
    jpg = png.with_suffix(".jpg")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(png), "-vf", "scale=960:-1", "-q:v", "6", jpg]
    )
    focus = adb("shell", "dumpsys window | grep -E 'mCurrentFocus|mInputMethodTarget'")
    print(f"STEP {png.stem} | {' '.join(focus.split())}", flush=True)
    if jpg.exists():
        print(f"SHOT {jpg.name} {base64.b64encode(jpg.read_bytes()).decode()}", flush=True)


def main(apk: str) -> None:
    SHOTS.mkdir(exist_ok=True)
    print(adb("install", "-r", apk))
    print(adb("shell", "wm", "size"), adb("shell", "wm", "density"))
    package = adb("shell", "pm list packages | grep -i iptv").strip().removeprefix("package:")
    print("package:", package)
    # Launch the way a TV home screen does.
    adb("shell", "monkey", "-p", package, "-c", "android.intent.category.LEANBACK_LAUNCHER", "1")
    shot("start-10s", 10)
    shot("start-40s", 30)

    # Sign in with the remote: Down to reach a field, OK to edit it.
    keys("DPAD_DOWN")
    shot("first-down")
    keys("DPAD_CENTER")
    text("10.0.2.2:8080")
    shot("server-typed")
    keys("DPAD_DOWN")
    shot("down-from-server")
    keys("TAB")
    text("demo_user")
    shot("user-typed")
    keys("TAB")
    text("demo_pass")
    shot("password-typed")
    keys("ENTER")
    shot("signed-in", 12)

    # Move around Live TV.
    for step in ("DPAD_DOWN", "DPAD_DOWN", "DPAD_RIGHT", "DPAD_DOWN", "DPAD_LEFT", "DPAD_LEFT"):
        keys(step)
        shot(f"live-{step.lower()}")
    keys("DPAD_RIGHT", "DPAD_RIGHT", "DPAD_DOWN")
    shot("live-before-ok")
    keys("DPAD_CENTER")
    shot("playing", 12)
    keys("DPAD_CENTER")
    shot("playing-ok")
    keys("DPAD_DOWN")
    shot("playing-down")
    print(adb("shell", "dumpsys", "meminfo", package)[:1800])
    keys("BACK")
    shot("back-from-player", 4)
    keys("BACK")
    shot("back-again", 4)
    print("process after Back:", adb("shell", "pidof", package, check=False).strip() or "gone")


if __name__ == "__main__":
    main(sys.argv[1])
