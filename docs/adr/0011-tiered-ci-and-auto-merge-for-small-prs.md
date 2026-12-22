# ADR 0011: Tiered CI and auto-merge for small PRs

- Status: Accepted
- Date: 2026-12-21

## Context

Every PR ran tests on Linux, macOS and Windows, CodeQL and a Claude review on each push,
and then waited for Ali to merge it before the next one could start. The macOS and
Windows runners are the slowest part of CI, and waiting for a human merge is slower still.
Most changes are in pure-Python `iptv_core`, where Linux catches nearly every failure.

## Decision

- **Feature PRs:** lint, mypy and pytest on Linux only. `check (ubuntu-latest)` is the
  only required check in the `main` ruleset.
- **Release PRs (`release-please--*`), pushes to `main`, a nightly run and manual runs:**
  the same checks on Linux, macOS and Windows, plus the app builds (`build-check.yml`,
  which calls `build.yml` without publishing) and CodeQL. A `full-ci` label opts a
  feature PR into the three-OS test run.
- **Claude review** runs on ready (non-draft) PRs only, again on each push to a ready PR,
  never on release or Dependabot PRs.
- **Auto-merge:** after the review, `claude-review.yml` turns on GitHub auto-merge
  (squash) when the PR has under 300 changed lines, touches nothing under `.github/`,
  has no `needs-human` label and the review left no inline comments on the head commit.
  A new push turns auto-merge off until that commit is reviewed. Release PRs never
  auto-merge. Auto-merge is turned on with Ali's fine-grained token (`AUTOMERGE_TOKEN`),
  because merges made with `GITHUB_TOKEN` start no workflows on `main`, which would stop
  release-please and the `main` checks.

## Alternatives rejected

- Keeping the three-OS matrix on every PR: safe but slow, and the Windows-only failures
  so far (fixture encoding) are also caught before release by the `main` and nightly runs.
- Auto-merging every green PR: no human or AI gate on large or CI-changing PRs.
- A separate approval bot: more setup than the review signal we already have.

## Consequences

- A macOS- or Windows-only break can land on `main` and is found by the `main` or nightly
  run rather than on the PR. Fix those first; tag platform-specific PRs `full-ci`.
- Changes to `.github/` (workflows, CODEOWNERS) always need Ali.
- Needs repo settings only Ali can change: allow auto-merge, the `AUTOMERGE_TOKEN`
  secret, and the ruleset's required checks.

## Update, 22 Dec 2026: macOS paused

Automatic runs (PRs, `main`, nightly, releases) test and build Windows and Linux only,
because the Mac app is paused (issue #118) and GitHub's Mac runners often queue and cancel.
A hand-started `build.yml` can still pick `macos` or `both`; a hand-started `ci.yml` has a
`macos` switch. To turn Mac back on, restore `macos-latest` in the `ci.yml` matrix and
make `build.yml` build `both` by default.
