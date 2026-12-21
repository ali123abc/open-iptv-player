#!/usr/bin/env bash
# Packs a `flet build` output into release files under dist/.
# Usage: packaging/package.sh macos|windows   (run from the repository root)
# Always makes open-iptv-player-<target>.zip; packaging/<target>/installer.sh, when
# present, adds the platform installer (.dmg on macOS, setup .exe on Windows).
set -euo pipefail

target="$1"
version=$(uv run --no-sync python -c \
  'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])' \
  | tr -d '\r')
export VERSION="$version"
export DIST="$PWD/dist"
mkdir -p "$DIST"

(cd "build/$target" && 7z a "$DIST/open-iptv-player-$target.zip" . > /dev/null)

if [ -f "packaging/$target/installer.sh" ]; then
  bash "packaging/$target/installer.sh"
fi
ls -l "$DIST"
