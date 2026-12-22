# CLAUDE.md

Guidance for Claude (and any AI agent) working in this repository. Read it fully before
changing anything. Humans: this is also the shortest accurate description of the project.

## What this is

A free, open-source IPTV player for a user's own Xtream Codes account. Python 3.12,
Flet 1.x UI, `flet-video` (media_kit / libmpv) for playback. Targets: macOS and Windows
first, iOS later. Full plan: `docs/plan.md`. Decisions: `docs/adr/`.

## Commands

```bash
make install     # uv sync
make check       # ruff lint + format check, mypy (strict, core), pytest — MUST pass
make format      # auto-fix lint and formatting
make test        # tests only
make run         # run the app (needs a display)
```

## Architecture rules (enforced by tests or review)

1. `src/iptv_core` never imports `flet`, `flet_video` or `iptv_app`
   (`tests/test_architecture.py` fails the build otherwise).
2. All Xtream response parsing goes through `iptv_core/models.py`. Models are lenient:
   IDs and numbers may arrive as strings or ints, empty strings mean missing.
3. Never load a full movie or series catalogue into the UI. Lines carry 70k+ movies
   (25 MB of JSON). Browse one category at a time; search goes through the local cache.
4. Every API call retries once on an empty body (provider load balancers do this).
5. Stop and release the current stream before starting another: many lines allow only
   one connection.
6. Guide (EPG) data must never block playback. Failures there are logged and ignored.
7. Colours come from the theme (`iptv_app/theme.py`, ADR 0013). Views use roles such as
   `ft.Colors.PRIMARY`, never a literal colour (`tests/test_theme.py` fails otherwise).
8. Any architecture change needs a new ADR in `docs/adr/` in the same PR.

## Security rules (non-negotiable)

- Never commit, log, print or put in fixtures any real server URL, username or password.
  Tests use `xtream.example.invalid` and `demo_user` / `demo_pass` only.
- Anything that may contain a URL goes through `iptv_core.redact.redact()` before logging.
- Credentials are stored with `keyring`, never in files.
- You do not have access to the maintainer's real account. Prove changes with tests and
  fixtures in `tests/fixtures/`. If something truly needs a real server, label the issue
  `needs-human` and say exactly what to check.

## How to work

- One issue per pull request; keep diffs small (aim for under ~300 changed lines).
- Branch names: `feat/<issue>-short-name`, `fix/<issue>-short-name`.
- PR titles and commits use Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`,
  `refactor:`, `ci:`, `chore:`). release-please builds versions and changelogs from them.
- Write or update tests first for core changes. New API calls need a fixture and a test.
- Before opening a PR (and after addressing review feedback), run the reviewer subagents
  in `.claude/agents/` on the branch and fix every blocking finding:
  `security-reviewer` and `test-reviewer` always, `xtream-quirks-reviewer` whenever
  `src/` changed. Run them in parallel and paste each verdict line into the PR.
- Fill in the PR template, including how you verified the change.
- Do not add dependencies without saying why in the PR description.
- Do not edit `CHANGELOG.md` by hand.

## Which model for which work (cost)

Credits are limited, so use the cheapest model that can do the job:

- **Opus:** architecture decisions and hard debugging only. Rare.
- **Sonnet 5.5:** the default. Feature tickets, UI work, reviews, CI fixes.
- **Haiku 5.5:** docs, writing and triaging tickets, small mechanical fixes.
- The GitHub workflows (`claude-review.yml`, `claude.yml`) run on Sonnet with a turn limit.
- At most two threads at once. A thread stops when its milestone is done.
- Overnight work runs as scheduled Sonnet runs that each take one or two
  `agent-ready` tickets, then stop.

## CI and merging (ADR 0011)

- Open a PR as a **draft** while you work. Drafts get the fast CI only: lint, mypy and
  pytest on Linux, `check (ubuntu-latest)`, the one required check.
- Mark the PR **ready for review** when done. That runs the Claude review; every later
  push to a ready PR is reviewed again, so push finished work, not work in progress.
- A ready PR **merges itself** (squash) when all of these hold: under 300 changed lines,
  no files under `.github/`, no `needs-human` label, the Claude review left no inline
  comments on the latest commit, and the required check passes. Otherwise Ali merges it.
  Squash merges use the PR title as the commit, so the title must be a Conventional Commit.
- Add `needs-human` to stop a PR merging itself. Release PRs (release-please) always
  wait for Ali.
- macOS and Windows tests, the app builds and CodeQL run on release PRs, on `main` and
  nightly, not on feature PRs. If a change is platform-specific (paths, encodings,
  keychain, packaging), add the `full-ci` label before your next push, or run the CI
  workflow by hand on the branch, and check the macOS and Windows results yourself.
- When Ali must try a build by hand (`needs-human`), start `build.yml` on the branch with
  the platform needed: `gh workflow run build.yml --ref <branch> -f targets=windows` (or
  `macos`, `both`). Each platform comments its own direct download link on the PR when it
  finishes. Link that comment to Ali; do not send him to the run page.
- When a nightly or `main` run fails, fix it before starting new work.
- Before asking Ali to approve or merge anything, wait until every check on the PR has
  finished and passed. Investigate and fix failures yourself (re-run once at most for
  GitHub runner flakiness). Only bring Ali a fully green PR, or one whose failure only
  Ali can fix, and say exactly what that is.

## Definition of done

`make check` passes locally and in CI, the reviewer subagents report no blocking
findings, acceptance criteria in the issue are met and ticked,
docs or ADRs updated if behaviour or architecture changed, no secrets in the diff.

## Layout

```
src/iptv_core/   client.py (Xtream API), models.py, redact.py, credentials.py
src/iptv_app/    main.py (Flet entry point); screens arrive in milestones 2-4
tests/           unit tests; fixtures/ holds fake API responses
docs/            plan.md, adr/
.claude/skills/  project skills: new-adr, add-xtream-endpoint
.claude/agents/  reviewer subagents: security, test, xtream-quirks
```
