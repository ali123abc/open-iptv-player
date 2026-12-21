---
name: new-adr
description: Record an architecture decision as a new ADR in docs/adr. Use whenever a change alters a decision listed in docs/adr/README.md or adds a new one.
---
1. Find the next number in `docs/adr/` (four digits).
2. Copy `docs/adr/template.md` to `docs/adr/NNNN-short-slug.md` and fill in Context,
   Decision, Alternatives rejected and Consequences. Keep it under a page.
3. If it replaces an older ADR, set the old one's Status to `Superseded by NNNN`.
4. Add a row to the table in `docs/adr/README.md`.
5. Mention the ADR in the PR description.
