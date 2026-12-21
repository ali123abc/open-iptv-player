# ADR 0012: Watch progress in its own per-account SQLite file

- Status: Accepted
- Date: 2026-12-21

## Context

M3 adds resume for movies and episodes and a Continue Watching row. Progress is written
every few seconds during playback and must survive catalogue refreshes. The catalogue
cache (ADR 0005) is disposable: it can be deleted or rebuilt at any time. Settings are a
small JSON file rewritten whole on every save.

## Decision

`iptv_core.progress.ProgressStore` keeps progress in a separate SQLite file in the
per-user data folder, one file per server and username (hashed name, like the catalogue).
Keys are `movie:<stream_id>` and `episode:<episode_id>`. Rules from the earlier prototype:
positions under 30 s are not stored, past 95% clears the entry, and only the 400 most
recent entries are kept.

## Alternatives rejected

- A table in the catalogue file: clearing the cache would lose the user's progress.
- The settings JSON: rewriting the file every few seconds during playback, and it is not
  per account.

## Consequences

Favourites and recently watched (M4) can live in the same file. Deleting the catalogue
cache never loses progress.
