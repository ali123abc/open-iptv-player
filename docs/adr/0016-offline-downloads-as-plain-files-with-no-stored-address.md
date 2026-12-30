# ADR 0016: Offline downloads as plain files, with no stored stream address

- Status: Accepted
- Date: 2026-12-30

## Context

Ali wants to save films and episodes for offline viewing on desktop. Xtream stream
addresses contain the username and password, many lines allow only one connection
(CLAUDE.md rule 5), and files are large, so transfers must survive dropped connections
and closing the app.

## Decision

`iptv_core.downloads` keeps a per-account SQLite list (hashed file name, like ADR 0012)
holding title, kind, id, extension, status and byte counts, and **never a stream
address**. The caller supplies the address at the moment a transfer starts. Files are
saved as `<kind>-<id>.<ext>` in a per-account folder in the user data directory, written
to a `.part` file first and continued with an HTTP `Range` request. A server that
ignores `Range` restarts the file. Transfers run one at a time, and `DownloadManager.pause()`
stops the transfer and closes its connection so playback gets the one allowed stream;
`resume()` carries on afterwards. Free disk space (plus a 200 MB margin) is checked
before writing. Errors are friendly and never include the address.

## Alternatives rejected

- Storing the address in the list: it would put credentials on disk outside the keychain.
- A parallel multi-connection downloader: lines allow one connection.
- Using a download library such as aria2: a new dependency and a bundled binary for one job.

## Consequences

The app must pause downloads before opening any stream and resume them afterwards.
Whole-series downloads can be built by queueing episodes. Android/Firestick is out of scope.
