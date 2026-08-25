# Build Status Ledger

**Updated:** August 25, 2026  
**Current cursor:** M2 - Ledger lifecycle and diagnostics

## Baseline already complete

- Standalone Git repository and JSON-first `pfi` CLI
- SQLite v1 ledger
- Selected-root scanning and SHA-256 hashing
- Plain text, PDF, and DOCX extraction
- FTS5 search and optional MPS text embeddings
- Versioned external evidence import
- Exact duplicate reports
- Sensitive-media tier scaffold and agent-review fallback
- Immutable selections and plan hashes
- Same-root no-overwrite move, journal, and undo
- Four shared Codex/Claude skills

Baseline commit: `f111c06 feat: add headless personal file intelligence kit`

## Completed milestones

- M1 - Durable project state

## Current milestone

M2 adds ordered schema evolution, integrity diagnostics, and verified backup before the ledger accumulates more valuable evidence.

## Validation history

- 2026-08-25: Four baseline tests passed.
- 2026-08-25: Disposable scan, hash, text extraction, FTS search, saved selection, exact duplicate report, proposal, preflight, move, and undo passed.
- 2026-08-25: Four skills validated and were linked into both `~/.codex/skills` and `~/.claude/skills`.

## Known risks

- Schema v1 has no ordered migration mechanism yet.
- Rename continuity is best effort.
- Jobs are mostly synchronous records without item attempts or recovery leases.
- Model IDs and sensitive-media thresholds are intentionally unselected.
- External review exports need stronger privacy policy.
- Transaction recovery records partial state but does not yet resume it.
- No quarantine action exists yet.

## Next action

Implement M2: migrations, `doctor`, and verified ledger backup.
