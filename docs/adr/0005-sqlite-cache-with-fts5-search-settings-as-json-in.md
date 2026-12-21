# ADR 0005: SQLite cache with FTS5 search, settings as JSON, in platformdirs folders

- Status: Accepted
- Date: 2026-12-21

## Context and decision

Catalogues reach 70k+ movies; the UI must never hold them all. SQLite gives fast browse, search and offline start.

## Alternatives rejected

Refetch on every launch, in-memory index.

## Consequences

Follow this unless a later ADR supersedes it.
