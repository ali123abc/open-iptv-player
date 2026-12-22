# ADR 0015: Settings screen and live theme switching

- Status: Accepted
- Date: 2026-12-22

## Context

ADR 0013 made themes data and promised a picker. Signal and Ident are now registered
beside Late Show. Spacing and corners are read when a control is built, so a new theme only
shows fully once the screens are built again.

## Decision

A fifth rail entry, Settings, opens `views/settings.py`: theme choice, the update-notice
switch and sign out. Choosing a theme saves its key, calls `apply_theme`, and rebuilds the
rail and sections from the same client and caches (`App._build_home`), then returns to
Settings. The player is never on screen while Settings is, so no stream is touched.
Signal and Ident change colours, fonts, corners and spacing only; layout differences
(dense rows, tiles) are separate issues. Their fonts are bundled with licences.

## Alternatives rejected

- Restart to apply a theme: poor, and the ticket asks for no restart.
- Recolour in place without rebuilding: spacing and corners would stay from the old theme.

## Consequences

Screens lose scroll position and open search text when the theme changes. The last
category is remembered, so each section reopens where it was.
