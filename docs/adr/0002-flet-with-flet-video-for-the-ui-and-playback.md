# ADR 0002: Flet with flet-video for the UI and playback

- Status: Accepted
- Date: 2026-12-21

## Context and decision

Flet builds macOS, Windows, iOS, Android and web apps from Python. flet-video uses media_kit (libmpv), which plays MPEG-TS, HLS and MKV, the formats IPTV providers serve. Chosen by the maintainer on 2026-12-21.

## Alternatives rejected

PySide6 (no iOS), a browser UI with a local server (cannot play MKV or many TS streams, needs a CORS proxy).

## Consequences

Follow this unless a later ADR supersedes it.
