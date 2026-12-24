# ADR 0016: Android keeps the account in the Android Keystore

- Status: Accepted
- Date: 2026-12-24

## Context and decision

ADR 0006 keeps the account in the OS keychain through `keyring`. Android has no keychain
that `keyring` can reach, so on the Firestick test build the account was not remembered.

On Android the app now uses `flet-secure-storage` (Flutter's secure storage, backed by the
Android Keystore). `iptv_app/secret_store.py` picks the store by platform: `keyring` on
Windows and macOS as before, secure storage on Android. It holds the same two values, the
account and the guide address, in the same JSON form (`iptv_core.secrets.encode_account`).
`iptv_core` still imports no Flet code.

## Alternatives rejected

- A plain file in the app's private folder: breaks the rule that credentials never sit in a
  file.
- Reaching the Keystore from Python with pyjnius: more code and more risk than the ready
  Flet package.

## Consequences

`flet-secure-storage` is a new dependency, built into every platform's app. If it causes
trouble in the desktop builds, make it Android-only. iOS (later) can use the same store.
