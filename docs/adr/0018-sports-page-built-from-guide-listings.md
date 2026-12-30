# ADR 0018: Sports page built from guide listings

- Status: Accepted
- Date: 2026-12-30

## Context

Ali wants a Sports page that shows football on air and coming up, with animation. The guide
is the only data source we have (ADR 0017 uses it for "Football now"). Scores, the match
clock, tables and club badges need an outside service that is not connected yet.

## Decision

- A Sports section sits in the rail after Guide. `iptv_core/fixtures.py` turns guide
  programmes for all live channels into `Fixture`s: football programmes, teams read from
  the title ("A v B", "League: A v B"), the same match on several channels merged into one
  fixture that lists every channel. It also picks football highlights programmes.
- `iptv_app/sports_service.py` reads channels a page at a time (rule 3), asks the guide once
  for the next two days and caches the answer for a minute. Guide trouble gives an empty page
  (rule 6).
- The page has a banner for the main match (live, else next), an Upcoming panel, a
  competitions row that filters, highlights, and a day-by-day schedule. Motion is plain
  Flet implicit animation (fade and slide in, a pulsing LIVE dot, floating badges, a turning
  ball, a progress bar that fills). The ticker stops by itself when the tab leaves the screen.
- All colours are theme roles (rule 7), including the stadium made of gradients.
- Scores, clock, table and badges are not drawn at all until a scores service gives data.
  Badges are initials in a circle; a picture takes their place later.

## Alternatives rejected

- Inventing placeholder scores or tables: they would read as real.
- Loading the whole guide into the page: a window query is enough.
- A literal green pitch and blue palette from the sketch: rule 7 and Ali's choice to keep
  the current theme.

## Consequences

- Team names depend on titles with "v", "vs" or "-"; other titles show whole.
- The rail gains an item, so section indexes after Guide moved by one.
- Visuals were checked in a drawn mockup and with off-screen tests, not on a real screen:
  Ali needs to look at a build.
