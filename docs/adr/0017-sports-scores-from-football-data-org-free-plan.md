# 17. Sports scores from the football-data.org free plan

Date: 2026-12-30

## Status

Accepted

## Context

The sports page wants fixtures, scores, league tables and team badges. The guide (EPG)
only gives programme titles. A free service is wanted; the app is for one person.

## Decision

Use football-data.org v4 with a key the user registers and pastes in Settings. The key
is kept in the keychain (like the guide address) and is never logged. The free plan gives
12 competitions, fixtures, tables and **delayed** scores with no match clock, at 10
requests a minute; the UI must work without a clock and without badges. Badges are
downloaded into the user's cache folder, never committed. The code is
`iptv_core/scores.py` and stays optional: with no key the sports page uses the guide only.
Guide titles are matched to fixtures by word overlap with a few aliases ("Man Utd").

## Consequences

True live scores and a match clock need a paid plan, not agreed. Whether the free plan
includes badges and what their terms allow is checked by the Settings "Test it" button.
