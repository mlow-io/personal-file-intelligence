# Build Status Ledger

**Updated:** August 25, 2026  
**Current cursor:** M7 - Agent surface and end-to-end acceptance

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
- M2 - Ledger lifecycle and diagnostics
- M3 - Evidence graph, requirements, taxonomies, and relationships
- M4 - Jobs, providers, and escalation
- M5 - Query and organization compiler
- M6 - Transaction expansion and capabilities

## Current milestone

M7 updates the Codex/Claude skills and validates the entire immediate-use workflow on disposable data.

## Validation history

- 2026-08-25: Four baseline tests passed.
- 2026-08-25: Disposable scan, hash, text extraction, FTS search, saved selection, exact duplicate report, proposal, preflight, move, and undo passed.
- 2026-08-25: Four skills validated and were linked into both `~/.codex/skills` and `~/.claude/skills`.
- 2026-08-25: Existing default ledger migrated from schema v1 to v2 without data loss.
- 2026-08-25: `doctor --no-paths` reported SQLite integrity OK and zero consistency issues.
- 2026-08-25: Verified SQLite backup created and recorded with SHA-256.
- 2026-08-25: Seven automated tests passed after migration and maintenance work.
- 2026-08-25: Evidence coverage exercised missing, ready, stale, and corrected states.
- 2026-08-25: Taxonomy immutability, artifact provenance, and exact duplicate relationships validated.
- 2026-08-25: Nine automated tests passed after the evidence knowledge layer.
- 2026-08-25: Built-in text jobs completed once and resumed without repeating successful items.
- 2026-08-25: External-agent request/export/import and expired-lease recovery validated.
- 2026-08-25: Eleven automated tests passed after provider and job orchestration.
- 2026-08-25: Identical QuerySpec runs reused the same immutable selection; changed membership produced an explicit refresh diff.
- 2026-08-25: Organization compilation produced stable plans and saved-rule shadow runs diffed projected actions.
- 2026-08-25: Thirteen automated tests passed after typed intent compilation.
- 2026-08-25: Plan-bound capabilities rejected effect mismatch and protected move/copy/quarantine execution.
- 2026-08-25: Verified copy and private quarantine both completed and undid without altering the original bytes.
- 2026-08-25: Fifteen automated tests passed after transaction expansion.

## Known risks

- Rename continuity is best effort.
- Jobs are mostly synchronous records without item attempts or recovery leases.
- Model IDs and sensitive-media thresholds are intentionally unselected.
- External review exports need stronger privacy policy.
- Transaction recovery records partial state but does not yet resume it.
- No quarantine action exists yet.

## Next action

Implement M7: update agent skills, install/validate them, and run the complete disposable acceptance workflow.
