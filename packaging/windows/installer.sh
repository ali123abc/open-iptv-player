#!/usr/bin/env bash
# Windows setup .exe from the flet build output, with Inno Setup (installed on the
# runner with Chocolatey when missing). Unsigned for now (issue #73).
set -euo pipefail

# Git Bash rewrites arguments that start with "/" (like /DAppVersion=...) as paths.
# Inno Setup's switches all look like that, so turn the rewriting off.
export MSYS2_ARG_CONV_EXCL="*"

iscc="/c/Program Files (x86)/Inno Setup 6/ISCC.exe"
if [ ! -x "$iscc" ]; then
  # Pinned so a release never picks up a changed package by surprise.
  choco install innosetup --version 6.4.3 --no-progress -y
fi

src=$(cygpath -w "$PWD/build/windows")
out=$(cygpath -w "$DIST")
"$iscc" "/DAppVersion=$VERSION" "/DSourceDir=$src" "/DOutputDir=$out" \
  "$(cygpath -w "$PWD/packaging/windows/installer.iss")"

setup="$DIST/Open-IPTV-Player-$VERSION-windows-setup.exe"
[ -f "$setup" ] || { echo "::error::installer was not built"; exit 1; }

# Prove it installs and uninstalls silently into a throwaway folder.
target=$(cygpath -w "$(mktemp -d)/app")
"$setup" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART "/DIR=$target"
[ -f "$(cygpath -u "$target")/open-iptv-player.exe" ] || {
  echo "::error::installed app not found"; exit 1; }
[ -f "$(cygpath -u "$target")/Licences/LGPL-2.1.txt" ] || {
  echo "::error::licence texts were not installed"; exit 1; }
"$(cygpath -u "$target")/unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
# The uninstaller relaunches itself from %TEMP% and returns at once: wait for it.
for _ in $(seq 30); do
  [ -f "$(cygpath -u "$target")/open-iptv-player.exe" ] || break
  sleep 1
done
[ ! -f "$(cygpath -u "$target")/open-iptv-player.exe" ] || {
  echo "::error::uninstall left the app behind"; exit 1; }
echo "Installer OK: $(basename "$setup")"
