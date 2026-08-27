# Changelog

All notable implementation changes are recorded here. Architecture reasoning belongs in `docs/current/DECISIONS.md`; active progress belongs in `docs/current/STATUS.md`.

## Unreleased - M8 Headless Pipeline Lab

### Added

- Added the canonical M8 execution-hardening memo and matching PDF covering incremental baseline indexing, scan generations, iCloud hydration, evidence scope, cross-language contracts, atomic persistence, resource governance, complexity limits, persistent workers, compact agent tools, and typed run orchestration.
- Added accepted ADRs for the hardening gate, staged baseline indexing, one-writer/resource-governor execution, immutable language-neutral contracts, and bounded `RunSpec` orchestration.
- Added schema v9 durable scan generations, worker leases/recovery, complete-versus-partial traversal state, materialization tracking, explicit hydration policy, bounded checkpoints, and migration coverage from schema v8.
- Added paged hashing, pre/post-read identity validation, idempotent hash reuse, bounded audit rehashing, and stale-input rejection.
- Added schema v10 durable pipeline runs, fixed stage records, append-only attempt history, stable child handles, and the resumable `pfi index` / `pfi run-show` surface.
- Added the complete baseline sequence for catalog, SHA-256, deterministic media fingerprints, exact/near relationships, and compact summary, with unchanged-work reuse and explicit media/comparison refusal ceilings.
- Added schema v11–v14 immutable workflow/provider releases, content-level evidence identity, append-only artifact generations, SQLite immutability triggers, and migration of legacy vectors into artifact-bound vector records.
- Added repository-owned JSON Schemas and a shared valid/invalid fixture corpus for provider, workflow, evaluation, review, query, organization, and RunSpec boundaries.
- Added atomic provider completion, stale-input revalidation, duplicate-byte evidence reuse, resource profiles/admission, image/PDF/text expansion limits, and bounded-memory vector top-k search metrics.
- Added a supervised framed-JSONL persistent worker with ready/heartbeat/result/shutdown frames and a no-download fixture provider.
- Added durable multi-root `runspec-run` baseline/workflow orchestration and cursor/byte-bounded `summary` views for jobs, selections, evidence coverage, and duplicate groups.

### Changed

- Established `main` at v0.2 commit `35f7bc5` as the reusable foundation and began `m8-headless-codex-pipeline-lab` as the explicit next-phase branch.
- Clarified that M8 remains headless and directly Codex-operated while evaluation, provider pipelines, and model selection are built; MCP and SwiftUI are deferred.
- Moved the active cursor to M8.1. Safe incremental indexing, atomic immutable evidence, resource and complexity bounds, and summary-first agent inspection now precede broad model downloads and the first personal-corpus enrichment run.
- Reconciled the README, quick start, North Star, phase, plan, implementation ledger, status, architecture, roadmap, and durable-agent read order with the M8.1 gate.
- Consolidated overlapping phase and implementation ledgers into one active release-candidate plan and one concise status document; Git and the changelog remain the detailed historical record.
- Replaced whole-run seen-file lists with generation-based disappearance reconciliation; only a complete traversal may mark unseen occurrences missing.
- Promoted Pillow and NumPy to core dependencies because deterministic thumbnails and perceptual hashes are part of baseline indexing rather than optional model enrichment.
- Replaced the legacy mutable vector read/write path with immutable artifact-bound vectors and made portable ledger export streaming and vector-payload-free.

## 0.2.0 - 2026-08-25

### Added

- Durable North Star, active plan, status ledger, architecture decision ledger, and changelog.
- Ordered, recorded SQLite schema migrations with newer-ledger protection.
- Ledger diagnostics for database integrity, foreign keys, derived-index drift, missing paths, interrupted work, and file fingerprint drift.
- Verified SQLite backups, portable JSON exports, and deterministic FTS rebuilds.
- Versioned evidence workflows and readiness evaluation across missing, stale, failed, low-confidence, corrected, and inapplicable states.
- Artifact provenance edges, superseding user corrections, immutable versioned taxonomies, and typed exact/inferred/user relationships.
- Provider registry with built-in text, trusted JSON-command, and explicit external-agent adapters.
- Durable job items and attempts with expiring leases, retry, resume, cancellation, external result import, and confidence/ambiguity escalation.
- Versioned QuerySpec predicates and deterministic immutable selection reuse/refresh diffs.
- Versioned OrganizationSpec rules with explicit precedence, ambiguity, unmatched, naming, path, and collision policy.
- Immutable saved rules and persisted shadow-run action diffs.
- Single-use capability approvals bound to exact proposal/hash, actor, effects, root, item/byte ceilings, and expiration.
- Root mutation locks and journal-first move, SHA-256-verified copy, and engine-controlled quarantine execution.
- Action-aware undo, quarantine records, copy cataloging, and partial transaction recovery inspection.
- Idempotent bootstrap for bundled workflows, taxonomy, providers, and escalation policy.
- Provider add-in guide and runnable JSON-command classifier skeleton.
- Updated repository-backed Codex/Claude skills and a complete index-to-undo acceptance test.

## 0.1.0 - 2026-08-25

### Added

- Persistent SQLite file/evidence ledger.
- Selected-root scan, SHA-256 hashing, text extraction, FTS search, optional MPS embeddings, and exact duplicate reports.
- Versioned external evidence import and sensitive-media escalation scaffold.
- Immutable selections, plan-hash proposals, preflight, same-root move execution, transaction journal, and undo.
- Shared Codex and Claude skills for indexing, enrichment, search, and organization.
