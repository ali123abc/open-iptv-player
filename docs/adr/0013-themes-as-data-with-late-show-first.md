# ADR 0013: Themes as data, with Late Show first

- Status: Accepted
- Date: 2026-12-21

## Context

The app used Flet's default dark look, with greys and ambers picked inside each view. Three
styles were mocked up: Late Show (dark plum, peach accent, artwork first), Signal (neutral
greys, dense) and Ident (deep teal, butter yellow, large shapes). The maintainer chose to
start with Late Show and wants people to be able to switch between all three later.

## Decision

`iptv_app/theme.py` holds every colour. A theme is a frozen `Theme` value with a stable key,
a name and a `Palette` whose fields are all required. `THEMES` is the registry.
`apply_theme` turns a palette into Material colour roles on the page, and the theme's fonts
into text styles. Spacing and corners are the theme's `Metrics`, read through `metrics()`.
Fonts are bundled in `src/assets/fonts` with their licences.

Views use roles only (`ft.Colors.PRIMARY`, `ON_SURFACE_VARIANT`). A test fails on any other
colour. The settings file stores the theme's key, and an unknown key falls back to Late Show.

## Alternatives rejected

- A seed colour (`color_scheme_seed`): Flutter picks the shades, so the design can't be matched.
- Constants imported by each view: changing theme would mean rebuilding every screen.
- Building all three themes now: two would go untested on screen until the picker exists.

## Consequences

Adding a theme is one new value, checked for completeness and contrast by the existing tests,
and roles let the page recolour without rebuilding views. Spacing is read when a view is
built, so a theme picker has to rebuild screens for it, but never the player (one stream). Layout is not part of a theme yet:
if Signal or Ident need different layouts, that is a new decision.
