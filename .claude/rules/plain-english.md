---
paths:
  - frontend/src/**
  - backend/api/**
  - backend/services/**
  - backend/domain/**
  - backend/db/schemas.py
  - backend/db/crud.py
  - docs/**
  - www/**
---

# Plain-English copy across the app and docs

Part of the Trusty Track agent guide; the index is in [`CLAUDE.md`](../../CLAUDE.md). Read this before writing or editing any user-facing text — UI labels, helper text, error banners, tooltips, activity-log phrases, demo refusals, docs, or website copy.

---

## Who is reading this

**The reader is a once-a-year parent volunteer, not a software engineer.** Many screens and guides are read while a line of children and parents is waiting at a check-in desk or the track.

- Lead with what the person sees or does, in short active-voice sentences.
- Avoid stacking em-dashes (`—`) in the same sentence or repeating rhetorical `"not X — it is Y"` contrast frames; use ordinary periods, commas, and short sentences instead.
- Enum *values*, GraphQL field names, and internal identifiers stay technical; only their **display text** and **error messages** must be plain English.
- Keep technical details (port names, baud rates, environment variables, SQLite recovery) out of the happy path — put them in troubleshooting or advanced notes.

## Concrete rules

1. **Use US English everywhere.**
   - `check` / `uncheck` (never `tick` / `untick`), `lineup` (never `line-up`), `penalized` (never `penalised`), `behavior` (never `behaviour`), `recognized` (never `recognised`), `labeled` (never `labelled`), `anonymized` (never `anonymised`), `afterward` (never `afterwards`), `anymore` (never `any more`), `forward` / `backward` (never `forwards` / `backwards`), `print dialog` (never `print dialogue`), `line` (never `queue`), `around $25` (never `twenty pounds`).
2. **Avoid developer, UI-kit, networking, and motorsport jargon in user copy.**
   - Don't use `modal`, `popover`, `disclosure`, `fieldset`, `combobox`, `chips`, `empty state`, `non-PII` / `zero-PII`, `discarded at the edge`, `fail silently`, `JSON snapshot`, `unbounded`, `seeds`, `scaffolds`, `mutates`, `sentinel`, `tautological`, `parc fermé`, `this install` / `install-wide` (say `Trusty Track` or `System Settings`), `Web Serial`, `serial proxy`, `WebSocket`, `SQLite`, `manifest`, `schema version`, `1-based`, or `NAKed`.
   - Gloss unavoidable acronyms on first use on a page (`spreadsheet (CSV)`, `Did Not Finish (DNF)`).
3. **Never leak code identifiers, raw exceptions, or GitHub issue numbers to users.**
   - Never interpolate raw `{e}` / `{exc}`, `info.field_name`, database row IDs, Python dicts, SQL table names (`RegistrationInfo`), or snake_case/camelCase parameter names (`racerIds`, `cycle_seconds`, `duration_seconds`, `advancement_num_racers`) into user-facing error strings. Log raw exceptions on the server (`logger.*`) and return a plain-English sentence telling the user what to do next.
   - Never put raw GitHub issue links (`#1234`) or changelog history (`"today's behavior"`, `"used to be called"`) in user-facing docs or UI copy.
4. **Keep `ACTION_PHRASES` and `_REFUSAL_LABELS` complete (enforced by CI).**
   - Every GraphQL `Mutation` must have a past-tense plain-English entry in `backend/domain/audit.py`'s `ACTION_PHRASES` (verified by `test_domain_audit.py`).
   - Every mutation in `backend/api/demo_policy.py`'s `REFUSED_MUTATIONS` must have a plain-English entry in `_REFUSAL_LABELS` (verified by `test_demo_mode.py`).
5. **Respect custom terminology and singular/plural.**
   - Never hardcode `"Den"`, `"Pack"`, or `"Car"` in UI copy — use `useTerminology()` (or neutral phrasing like `"racer"` / `"group"`). This includes `confirm()` and `showAlert()` strings, not just JSX tags.
   - Use proper singular/plural (`1 photo`, `2 photos`), never robotic `photo(s)` or `racer(s)`.
6. **Keep docs, e2e specs, and UI labels in sync.**
   - Use GitHub-style callouts (`> [!NOTE]`, `> [!TIP]`, `> [!WARNING]`) in `docs/` — never MkDocs `!!! note` (verified by `test_docs_stay_current.py`).
   - Whenever you rename a visible UI label, grep `docs/` and `frontend/e2e/` for the old label and update both in the same PR.
