# Project plan

The living plan is the shared document
[IPTV Player: project plan](https://claude.ai/artifact/W4ZBnMqxfY9C1jPBM2nYNz)
(private to the maintainer). This file keeps the parts contributors need in the repo.

## Goal

A free, open-source player for a user's own Xtream Codes account: macOS and Windows
first, iOS later, built largely by AI agents through GitHub with a human merging.

## Roadmap

| Milestone | Scope | Exit gate |
| --- | --- | --- |
| M0 Foundation | Repo, CI on 3 OSes, CLAUDE.md, templates, automation | CI green on all three |
| M1 Core client | Xtream client, models, SQLite cache + FTS search, keychain, fixtures | Sign-in and catalogue sync tested |
| M2 Desktop MVP | Sign-in screen, live categories and channels, playback | Maintainer watches live TV on a Mac |
| M3 Movies and series | Browse, detail pages, playback with audio and subtitle tracks, resume | VOD and series play, resume works |
| M4 Guide and comfort | Now/next via external XMLTV, guide, search, favourites, recent | Usable day to day |
| M5 Release 1.0 | Mac and Windows builds on GitHub Releases | Installs on a clean machine |
| M6 iOS | `flet build ipa`, HLS playback, TestFlight or sideload | Plays on an iPhone |
| Later | Catch-up TV, multiple accounts, web mode, Android TV | |

## Provider lessons (measured on a real line by an earlier prototype)

- Catalogues are huge: ~74k movies and ~14k series; full lists are 20-25 MB of JSON.
  Sync to SQLite in the background, browse per category, search with FTS5.
- The host may be a load balancer that 302s streams to a delivery node with
  root-relative segment URLs: always resolve against the final URL.
- The balancer sometimes returns an empty body: retry once.
- Lines may allow only one concurrent connection: release a stream before the next.
- The provider may have no EPG at all: guide data comes from an external XMLTV source
  matched by channel name, and never blocks playback. See "Guide data" below.
- ~20% of movies are MKV: fine with mpv, impossible in a browser.
- Category names mix languages and dub/subtitle markers: a configurable language filter
  classifies by markers in priority order (dub markers first), not by character set.
- Resume rules: ignore positions under 30 s, clear past 95%.

## Guide data (what the Guide tab and now/next rely on)

- **Where it comes from:** a guide address the person pastes in (kept in the keychain, never
  in a file) wins; with none, the app asks the account's own `xmltv.php`, built in memory and
  never stored. On the line the Guide tab was built against, the account's own listing came
  back **empty**, while a separate XMLTV file (gzip) worked. Treat the account's own guide as
  "may be empty": the Guide tab then offers "Add a guide address". Whether other providers
  fill it in is still open (issue #127).
- **Matching channels to guide entries:** the provider's `epg_channel_id` first
  (case-insensitive; junk ids such as `0` or `none` are ignored), then the channel name.
  "+1" channels match by name first so they do not take the base channel's programmes.
  Matching is keyed by channel name today (repeated names share one id); keying by stream id
  is the proper fix (issue #157).
- **Limits:** a guide download is capped at 400 MB and 5 minutes; the empty-body retry applies
  here too. Only a window around now is kept (2 hours back, 2 days ahead). The stored guide
  is refreshed after 6 hours; a source that failed is not asked again for 6 hours (a manual
  refresh still asks), and a guide from another address or account is never shown. Only a
  fingerprint of the address without its password is kept, never the address.
- **Never blocks playback (rule 6):** every guide failure is logged and ignored.
- Where to look: the Guide tab is PR #137; the store is `src/iptv_core/guide.py`, the app side
  `src/iptv_app/guide_service.py` and `guide_grid.py`.

## AI ways of working

- `CLAUDE.md` holds the rules every agent follows; `make check` is the single gate.
- Issues use the *Agent task* template: goal, acceptance criteria, files, out of scope.
- `@claude` on an issue or PR runs the Claude Code GitHub Action (`claude.yml`).
- Before opening a PR, agents run the reviewer subagents in `.claude/agents/`
  (security, tests, Xtream quirks) and fix blocking findings.
- CI is tiered (ADR 0011): every PR runs lint, types and tests on Linux; release PRs,
  `main` and a nightly run add macOS, Windows, the app builds and CodeQL.
- Ready (non-draft) PRs get an automated Claude review (`claude-review.yml`). Small PRs
  with a clean review and green checks merge themselves; release PRs, `.github/` changes
  and anything labelled `needs-human` wait for Ali.
- Labels route work: `agent-ready`, `needs-human`, `good-first-issue`.
- Architecture changes need an ADR in the same PR.
