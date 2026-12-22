# Contributing

Thanks for helping. This project is built by people and AI agents together, with the same
rules for both. Read [CLAUDE.md](CLAUDE.md): it is the source of truth for conventions.

1. Pick or open an issue. Issues labelled `agent-ready` have complete specs.
2. Branch from `main`: `feat/<issue>-short-name`.
3. Run `make check` before pushing.
4. Open a PR using the template, titled with a Conventional Commit (`feat: add live guide`).
5. CI and an automated Claude review run on every PR. A maintainer merges.

Never include real IPTV server addresses or credentials anywhere: code, tests, issues,
screenshots or logs. The same goes for provider names, playlists, channel logos and real
film or TV posters: use made-up names and placeholder artwork.
