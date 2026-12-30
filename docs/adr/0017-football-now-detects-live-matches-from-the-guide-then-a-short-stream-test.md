# ADR 0017: Football now finds matches from the guide, then confirms with a short stream test

- Status: Accepted
- Date: 2026-12-30

## Context

Ali wants a Live TV group of channels with a football match on air now, each confirmed
live. The provider exposes no "on air" field, and many lines allow one connection (rule 5),
so any test competes with playback and downloads. A guide also lists replays, highlights
and talk shows as football (rule 6: the guide may be missing or wrong).

## Decision

- `iptv_core/football.py` picks candidates from the channel's current guide programme
  (title must name football and not look like a replay, highlights or talk show). A channel
  with no current programme falls back to a football keyword in its name.
- Each candidate is confirmed by opening its stream, reading a few KB and closing it. One
  test at a time, at most 12 per batch (batches repeat until all are checked or the line is needed), results remembered for five minutes.
- Tests run only while nothing plays and no download transfers. Starting playback cancels a
  running check and waits for its stream to close before the player opens.
- The group is a pseudo category ("Football now") that fills as channels are confirmed.
  Channels are read one category at a time from the cache (rule 3).
- No outside fixtures website (that is #140).

## Alternatives rejected

- Trusting the guide alone: lists replays and shows channels that are down.
- Testing while something plays: a second connection is refused or kicks the viewer off.
- Probing every sports channel on a timer: uses the line when Ali wants it.

## Consequences

- Words in `NOT_LIVE` can hide a real match titled with them (for example "Show"); the
  list is a constant to tune.
- A long candidate list takes several batches; the note shows how many are still to check.
- Real-account behaviour (guide titles, stream test timing) is untested here and needs
  Ali's check.
