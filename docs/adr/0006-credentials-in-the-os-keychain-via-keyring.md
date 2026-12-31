# ADR 0006: Credentials in the OS keychain via keyring

- Status: Accepted
- Date: 2026-12-21

## Context and decision

The password never touches disk in plain text.

## Alternatives rejected

.env or settings files.

## Consequences

Follow this unless a later ADR supersedes it.

## Amendment (31 Dec): one keychain item

The guide source used to be a second keychain item. macOS asks for the login password per
item (and again after each unsigned reinstall), so the guide source now lives in the same
`account` entry, which is read once per launch and cached in memory. An old separate
`guide-url` item is merged into it on first read and deleted. Future secrets (such as a
scores key) should join this entry rather than add items.
