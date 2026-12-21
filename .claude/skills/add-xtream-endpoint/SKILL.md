---
name: add-xtream-endpoint
description: Add support for a new Xtream Codes player_api.php action to iptv_core, with model, fixture and tests.
---
1. Add or extend a lenient model in `src/iptv_core/models.py` (string-or-int IDs,
   `OptStr`/`OptInt` for fields that can be empty). Ignore unknown fields.
2. Add a fake response in `tests/fixtures/<action>.json` using only fake data
   (`example.invalid` hosts, made-up names). Include at least one quirky row
   (number as string, empty string, unknown key).
3. Add a method to `XtreamClient` in `src/iptv_core/client.py` that calls `self._get(...)`
   and validates with a module-level `TypeAdapter`.
4. Add tests in `tests/test_client.py` with `respx`, covering the quirky row.
5. Run `make check`.
