# Changelog

All notable implementation changes are recorded here. Architecture reasoning belongs in `docs/current/DECISIONS.md`; active progress belongs in `docs/current/STATUS.md`.

## Unreleased

### Added

- Durable North Star, active plan, status ledger, architecture decision ledger, and changelog.
- Ordered, recorded SQLite schema migrations with newer-ledger protection.
- Ledger diagnostics for database integrity, foreign keys, derived-index drift, missing paths, interrupted work, and file fingerprint drift.
- Verified SQLite backups, portable JSON exports, and deterministic FTS rebuilds.
- Versioned evidence workflows and readiness evaluation across missing, stale, failed, low-confidence, corrected, and inapplicable states.
- Artifact provenance edges, superseding user corrections, immutable versioned taxonomies, and typed exact/inferred/user relationships.

## 0.1.0 - 2026-08-25

### Added

- Persistent SQLite file/evidence ledger.
- Selected-root scan, SHA-256 hashing, text extraction, FTS search, optional MPS embeddings, and exact duplicate reports.
- Versioned external evidence import and sensitive-media escalation scaffold.
- Immutable selections, plan-hash proposals, preflight, same-root move execution, transaction journal, and undo.
- Shared Codex and Claude skills for indexing, enrichment, search, and organization.
