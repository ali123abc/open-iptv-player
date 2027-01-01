# Open IPTV Player

A free, open-source player for your own **Xtream Codes** IPTV account, for macOS and
Windows, with iOS to follow. Written in Python with [Flet](https://flet.dev) and an
mpv-based video engine, so it plays MPEG-TS, HLS and MKV streams directly.

> This app provides no content. Only use it with services you have the right to access.
> Not affiliated with any provider. See [Disclaimer](#disclaimer).

## Why this exists

If your IPTV provider gives you an Xtream Codes login, you need a player to use it. Many
of the players on offer are closed source, ask for payment or a subscription just to
open your own account, or are hard to trust with a username and password. This project is
a free alternative anyone can read, build and check:

- **Free and open source** (MIT), with no ads, accounts, tracking or paid tier.
- **Your login stays with you.** It is kept in your operating system's keychain and is
  masked in logs. The app talks only to the server you enter.
- **No content included.** There are no channels, playlists or provider details in the
  app or the repository.

## Disclaimer

This project is a media player. It does not supply, host, link to or recommend any
channels, films, playlists or providers, and it ships with none. It only plays what your
own account serves, using the server address, username and password you enter.

- You are responsible for making sure you have the right to access and watch what your
  provider streams, where you live. Using an unlicensed service can be illegal.
- The project is not affiliated with, endorsed by or sponsored by any IPTV provider,
  broadcaster or rights holder, or by Xtream Codes.
- The software is provided "as is", without warranty (see [LICENSE](LICENSE)). This
  notice is not legal advice and does not give anyone legal protection.

Please do not put provider names, server addresses, playlists, logins, channel logos or
real film posters in issues, pull requests, screenshots or the repository. Tests use only
fake data. See [CONTRIBUTING.md](CONTRIBUTING.md).

### Copyright complaints

If you believe something in this repository infringes your copyright, please
[open an issue](https://github.com/ali123abc/open-iptv-player/issues/new) with the file
and what you object to, or, if you would rather not post publicly, use GitHub's private
route: **Security > Report a vulnerability** on this repository. We will look promptly and
remove anything that should not be here. The app itself does not host any content, so we
cannot remove material from a third-party provider's service.

## Install

Download the Windows setup from the
[latest release](https://github.com/ali123abc/open-iptv-player/releases/latest).
**Windows** comes with every release. **macOS** builds (Apple silicon) are attached now and
then, so the newest release may not have one. A 2016 Intel MacBook flashes and lags badly
([issue #118](https://github.com/ali123abc/open-iptv-player/issues/118)).
The apps are not code-signed yet, so the first launch needs one extra step:

- **macOS:** System Settings > Privacy & Security > **Open Anyway**, or run
  `xattr -dr com.apple.quarantine "/Applications/Open IPTV Player.app"`.
- **Windows:** when SmartScreen appears, click **More info**, then **Run anyway**.

On a Mac, `bash scripts/install-mac.sh` does the download, install and the step above in
one go (details in [docs/install.md](docs/install.md)).

Full steps, updating and uninstalling: [docs/install.md](docs/install.md).

## Status

Windows ships with every release; macOS builds come now and then (see above). See [docs/plan.md](docs/plan.md) for the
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

Decisions are recorded in [docs/adr](docs/adr). Licences of bundled software: [docs/licences.md](docs/licences.md). Contributions, human or AI, follow
[CONTRIBUTING.md](CONTRIBUTING.md) and [CLAUDE.md](CLAUDE.md).

## Security

Credentials are kept in your OS keychain and are masked in logs. Please report
security issues as described in [SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE). Bundled software and its licences (the video engine is LGPL):
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
