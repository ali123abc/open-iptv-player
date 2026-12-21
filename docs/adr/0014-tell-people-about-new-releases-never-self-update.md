# ADR 0014: Tell people about new releases, never self-update

- Status: Accepted
- Date: 2026-12-21

## Context

1.0 ships as a macOS disk image and a Windows installer from GitHub Releases. People
need to hear about fixes, but the app is unsigned for now (see #73), runs with the
user's Xtream credentials, and has no update server of its own.

## Decision

- Once a day, after sign-in and in the background, the app asks the GitHub Releases
  API for the latest release (`iptv_core.updates`). No account details are sent.
- If it is newer than the installed version (`iptv_core.version`, bumped by
  release-please), a dismissable notice links to the release page on github.com. Each
  version is announced once.
- The check can be turned off (`Settings.check_updates`). Every failure is logged and
  ignored; start-up and playback never wait for it.
- The app never downloads or installs anything itself.

## Alternatives rejected

- Self-updating frameworks (Sparkle, WinSparkle, Squirrel): need signing keys and an
  appcast, add native dependencies to the Flet build, and run code we downloaded.
- No update check: people would stay on old versions with known provider workarounds
  missing.

## Consequences

- Updating is a manual download, the same as the first install.
- The unauthenticated API allows 60 requests an hour per IP; one a day is far below it.
- If the repository moves, `LATEST_URL` must change in the same release.
