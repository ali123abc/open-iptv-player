#!/usr/bin/env bash
# Installs or updates Open IPTV Player on a Mac.
#
#   bash scripts/install-mac.sh                      newest release that has a Mac build
#   bash scripts/install-mac.sh ~/Downloads/x.zip    a zip you already downloaded
#
# The zip can be the release's open-iptv-player-macos.zip, or the file an Actions test build
# gives you (it holds that zip inside). Test builds need a GitHub sign-in to download, so
# download them in the browser and pass the file here.
#
# What it does, in order, and says before each step:
#   1. gets the zip (download, or the file you gave) and checks it holds the app;
#   2. puts the app in /Applications (or ~/Applications if that is not writable),
#      keeping the old copy aside until the new one is in place;
#   3. clears the "downloaded from the internet" mark on THAT APP ONLY;
#   4. moves older copies of the app and old downloaded build zips to the Trash;
#   5. opens the app.
# It never turns off Gatekeeper or changes any system setting. Your saved login (Keychain),
# settings and downloaded films and episodes live outside the app and are not touched.
#
# For tests: IPTV_RELEASES_URL, IPTV_INSTALL_DIR, IPTV_DOWNLOADS_DIR, IPTV_TRASH_DIR,
# IPTV_OTHER_APP_DIRS and IPTV_NO_OPEN=1 replace the real places.
set -euo pipefail

REPO="ali123abc/open-iptv-player"
APP_NAME="Open IPTV Player.app"
RELEASES_URL="${IPTV_RELEASES_URL:-https://api.github.com/repos/$REPO/releases?per_page=30}"
DOWNLOADS="${IPTV_DOWNLOADS_DIR:-$HOME/Downloads}"
TRASH="${IPTV_TRASH_DIR:-$HOME/.Trash}"
OTHER_APP_DIRS="${IPTV_OTHER_APP_DIRS-/Applications:$HOME/Applications}"
# Real downloads are HTTPS from this repo's releases only; the test override lifts that.
PROTO=(--proto '=https' --proto-redir '=https')
if [ -n "${IPTV_RELEASES_URL:-}" ]; then PROTO=(); fi

say() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/iptv-install.XXXXXX")
trap 'rm -rf "$work"' EXIT

pick_install_dir() {
  if [ -n "${IPTV_INSTALL_DIR:-}" ]; then
    mkdir -p "$IPTV_INSTALL_DIR"
    printf '%s' "$IPTV_INSTALL_DIR"
  elif [ -w /Applications ]; then
    printf '%s' /Applications
  else
    mkdir -p "$HOME/Applications"
    printf '%s' "$HOME/Applications"
  fi
}

# Prints "<tag> <url>" for the newest non-pre-release that has a Mac zip, or nothing.
newest_mac_release() {
  curl "${PROTO[@]}" -fsSL -H 'Accept: application/vnd.github+json' "$RELEASES_URL" | awk '
    /"tag_name"/ { tag = $2; gsub(/[",]/, "", tag); pre = "" }
    /"prerelease"/ { pre = $2; gsub(/,/, "", pre) }
    /"browser_download_url"/ {
      url = $2; gsub(/[",]/, "", url)
      if (pre == "false" && url ~ /macos\.zip$/) { print tag, url; exit }
    }'
}

unzip_to() { # zip dir
  mkdir -p "$2"
  if command -v ditto >/dev/null 2>&1; then ditto -x -k "$1" "$2"; else unzip -q "$1" -d "$2"; fi
}

zip=""
if [ "$#" -ge 1 ]; then
  zip="$1"
  [ -f "$zip" ] || die "no such file: $zip"
  say "Using the file you gave: $zip"
else
  say "Looking for the newest release with a Mac build..."
  found=$(newest_mac_release || true)
  if [ -z "$found" ]; then
    cat >&2 <<MSG
No release has a Mac build attached right now (releases are Windows only; Mac builds are
attached by hand now and then). Nothing was changed.

Either ask for a Mac build to be attached to the newest release (Actions > Build apps >
Run workflow > macos, with release_tag set), or download a Mac test build in your browser
and run:  bash $0 ~/Downloads/<the file>.zip
MSG
    exit 2
  fi
  tag=${found%% *}
  url=${found#* }
  if [ -z "${IPTV_RELEASES_URL:-}" ]; then
    case "$url" in
      "https://github.com/$REPO/releases/download/"*) ;;
      *) die "the release lists a download address that is not from this project: stopping" ;;
    esac
  fi
  say "Newest Mac build: $tag"
  say "Downloading it..."
  zip="$work/download.zip"
  curl "${PROTO[@]}" -fSL --progress-bar -o "$zip" "$url"
fi

say "Checking the download..."
[ -s "$zip" ] || die "the file is empty"
unzip_to "$zip" "$work/outer"
src="$work/outer"
app=$(find "$src" -maxdepth 2 -name '*.app' -type d | head -1 || true)
if [ -z "$app" ]; then
  inner=$(find "$src" -maxdepth 2 -name '*macos*.zip' | head -1 || true)
  [ -n "$inner" ] || die "this file has no Mac app inside (is it the Windows build?)"
  unzip_to "$inner" "$work/inner"
  app=$(find "$work/inner" -maxdepth 2 -name '*.app' -type d | head -1 || true)
fi
[ -n "$app" ] || die "this file has no Mac app inside"
[ "$(basename "$app")" = "$APP_NAME" ] || die "unexpected app name: $(basename "$app")"
[ -d "$app/Contents/MacOS" ] || die "the app in this file looks incomplete"
say "The file holds $APP_NAME."

dir=$(pick_install_dir)
target="$dir/$APP_NAME"
say "Installing to $dir ..."
if [ -d "$target" ]; then
  mv "$target" "$dir/.$APP_NAME.previous"  # kept beside it until the new copy is in place
fi
if ! cp -R "$app" "$target"; then
  rm -rf "$target"
  if [ -d "$dir/.$APP_NAME.previous" ]; then mv "$dir/.$APP_NAME.previous" "$target"; fi
  die "could not copy the app; your previous copy is back in place"
fi

say "Clearing the downloaded-from-the-internet mark on this app only..."
xattr -dr com.apple.quarantine "$target" 2>/dev/null || true

# Clean-up: move (never delete) older copies and old build zips to the Trash.
mkdir -p "$TRASH"
moved=0
stamp=$(date +%Y%m%d-%H%M%S)
to_trash() {
  local item="$1" name dest n
  name=${2:-$(basename "$item")}
  dest="$TRASH/$name.$stamp"
  n=1
  while [ -e "$dest" ]; do dest="$TRASH/$name.$stamp.$n"; n=$((n + 1)); done
  mv "$item" "$dest"
  say "  moved to the Trash: $item"
  moved=$((moved + 1))
}
if [ -d "$dir/.$APP_NAME.previous" ]; then
  to_trash "$dir/.$APP_NAME.previous" "$APP_NAME"
fi
# An older copy in the other Applications folder, if any.
others=()
if [ -n "$OTHER_APP_DIRS" ]; then IFS=: read -r -a others <<< "$OTHER_APP_DIRS"; fi
for other in ${others[@]+"${others[@]}"}; do
  candidate="$other/$APP_NAME"
  if [ -n "$other" ] && [ "$other" != "$dir" ] && [ -d "$candidate" ]; then
    to_trash "$candidate"
  fi
done
# Old downloaded build files, matching only this app's own names. Never the file just used.
if [ -d "$DOWNLOADS" ]; then
  for f in "$DOWNLOADS"/open-iptv-player-macos*.zip "$DOWNLOADS"/Open-IPTV-Player-*-macos.dmg; do
    [ -e "$f" ] || continue
    [ "$f" -ef "$zip" ] && continue
    to_trash "$f"
  done
fi
[ "$moved" -gt 0 ] || say "  nothing to clean up"

say "Installed $target"
if [ -z "${IPTV_NO_OPEN:-}" ]; then
  say "Opening it..."
  open "$target"
fi
