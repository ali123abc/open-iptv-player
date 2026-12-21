# Open IPTV Player

A free, open-source player for your own **Xtream Codes** IPTV account, for macOS and
Windows, with iOS to follow. Written in Python with [Flet](https://flet.dev) and an
mpv-based video engine, so it plays MPEG-TS, HLS and MKV streams directly.

> This app ships **no channels, playlists or content**. It only plays an account you
> already have, using the server URL, username and password your provider gave you.

## Install

Download the macOS disk image or the Windows setup from the
[latest release](https://github.com/ali123abc/open-iptv-player/releases/latest).
The apps are not code-signed yet, so the first launch needs one extra step:

- **macOS:** System Settings > Privacy & Security > **Open Anyway**, or run
  `xattr -dr com.apple.quarantine "/Applications/Open IPTV Player.app"`.
- **Windows:** when SmartScreen appears, click **More info**, then **Run anyway**.

Full steps, updating and uninstalling: [docs/install.md](docs/install.md).

## Status

Working towards 1.0 for macOS and Windows. See [docs/plan.md](docs/plan.md) for the
plan and roadmap.

## Quick start (development)

```bash
# needs uv: https://docs.astral.sh/uv/
make install     # create .venv and install everything
make run         # launch the desktop app
make check       # lint + type check + tests (the gate for every PR)
```

## How it is built

| Layer | Package | Rule |
| --- | --- | --- |
| Core | `src/iptv_core` | Xtream client, models, cache, filters. **No UI imports.** |
| App | `src/iptv_app` | Flet screens and the video player. Uses the core. |

Decisions are recorded in [docs/adr](docs/adr). Contributions, human or AI, follow
[CONTRIBUTING.md](CONTRIBUTING.md) and [CLAUDE.md](CLAUDE.md).

## Security

Credentials are kept in your OS keychain and are masked in logs. Please report
security issues as described in [SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE).
