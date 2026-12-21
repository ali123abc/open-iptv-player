# ADR 0003: Two layers: iptv_core and iptv_app

- Status: Accepted
- Date: 2026-12-21

## Context and decision

The core has no UI imports, so it is tested headless and can back a later web mode. Enforced by tests/test_architecture.py.

## Alternatives rejected

A single package.

## Consequences

Follow this unless a later ADR supersedes it.
