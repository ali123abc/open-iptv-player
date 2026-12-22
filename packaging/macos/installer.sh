#!/usr/bin/env bash
# Disk image with the app and an Applications shortcut: open it, drag, done.
# Unsigned for now (issue #73); docs/install.md explains the first-launch step.
set -euo pipefail

app=$(ls -d build/macos/*.app | head -1)
staging=$(mktemp -d)
cp -R "$app" "$staging/"
cp -R build/macos/Licences "$staging/Licences"
ln -s /Applications "$staging/Applications"
dmg="$DIST/Open-IPTV-Player-$VERSION-macos.dmg"

# hdiutil sometimes reports "Resource busy" on CI runners: try up to three times.
for attempt in 1 2 3; do
  if hdiutil create -volname "Open IPTV Player" -srcfolder "$staging" \
      -fs HFS+ -format UDZO -ov "$dmg"; then
    break
  fi
  [ "$attempt" = 3 ] && exit 1
  sleep 5
done
hdiutil verify "$dmg"

# Check what people will see: the app (runnable) and the Applications shortcut.
mnt=$(mktemp -d)
hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$dmg" > /dev/null
trap 'hdiutil detach "$mnt" > /dev/null || true' EXIT
exe=$(ls "$mnt"/*.app/Contents/MacOS/* | head -1)
[ -x "$exe" ] || { echo "::error::no runnable app inside the disk image"; exit 1; }
[ -f "$mnt/Licences/LGPL-2.1.txt" ] || { echo "::error::no licence texts in the image"; exit 1; }
[ -L "$mnt/Applications" ] || { echo "::error::no Applications shortcut in the image"; exit 1; }
echo "Disk image OK: $(basename "$dmg")"
