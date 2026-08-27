# Active Build Plan

**Horizon:** Resource-bounded headless pipeline proving and model selection

**Current milestone:** M8.1 - Execution and Contract Hardening

## M1 - Durable project state

Deliver:

- North Star and authority rules
- Active milestone plan
- Status and validation ledger
- Append-only architecture decisions
- Changelog

Acceptance:

- A future agent can determine what the project is, what is complete, what is next, and which decisions are authoritative without reading chat history.

## M2 - Ledger lifecycle and diagnostics

Deliver:

- Ordered migrations from schema v1
- Schema migration history
- `doctor` integrity and consistency checks
- Safe database backup/export
- Rebuildable FTS/vector diagnostics
- Root and artifact inventory

Acceptance:

- Existing v1 databases migrate without data loss.
- A new database reaches the latest schema.
- `doctor` detects intentionally created inconsistencies in tests.
- Backup produces a verified SQLite copy.

## M3 - Evidence graph, requirements, taxonomies, and relationships

Deliver:

- Evidence applicability/state model
- Requirements and coverage evaluation
- Artifact input/provenance edges
- Explicit user corrections
- Versioned taxonomy definitions
- Typed item relationships with evidence and review status

Acceptance:

- A workflow can return `ready` or a typed list of missing/stale/failed evidence needs.
- A correction overrides model evidence without deleting it.
- Exact duplicate and inferred relationships remain distinguishable.

## M4 - Jobs, providers, and escalation

Deliver:

- Provider registry and capabilities
- Persisted job items and attempts
- Lease, heartbeat, retry, cancel, resume, and supersede semantics
- General escalation policies using confidence, risk, cost, and privacy
- Synchronous built-in worker runner with a future process boundary

Acceptance:

- Interrupted jobs can be resumed without repeating completed items.
- Provider output is imported through the evidence contract.
- An ambiguous result advances to the next allowed tier.

## M5 - Query and organization compiler

Deliver:

- Versioned `QuerySpec`
- Versioned `OrganizationSpec`
- Inclusion, exclusion, precedence, destinations, naming, and ambiguity policies
- Saved rules and shadow evaluation
- Selection refresh/diff instead of silent rebasing

Acceptance:

- A typed spec compiles deterministically into the same selection and proposal for unchanged state.
- Shadow rules report projected actions without mutation.

## M6 - Transaction expansion and capabilities

Deliver:

- Move, copy, and quarantine actions
- Root mutation locks
- Capability approvals bound to plan hash, effect, limits, roots, actor, and expiration
- Recovery inspection and resume guidance
- Verified cross-volume copy path without automatic source removal until verification

Acceptance:

- Every action is journaled before mutation.
- Collision, stale source, expired approval, and scope violations block.
- Copy and quarantine are reversible or explicitly retained.

## M7 - Agent surface and end-to-end acceptance

Deliver:

- Updated compact CLI
- Updated Codex/Claude skills
- Machine-readable schemas and examples
- Disposable fixture corpus and complete demonstration
- Final status, roadmap, and immediate-use commands

Acceptance:

- Skill validation and automated tests pass.
- Index → evidence need → job → search → rule → proposal → approval → transaction → undo succeeds on disposable data.

## M8 - Headless Codex-operated pipeline lab

Operating boundary:

- Codex directly drives `bin/pfi`, repository skills, provider jobs, and JSON artifacts.
- PFI owns deterministic state, evidence, evaluation, specifications, approvals, and transactions.
- MCP, SwiftUI, background product surfaces, and managed-vault expansion are deferred.

Deliver:

- Hash-pinned private evaluation sets and owner-authored ground truth
- Evaluation runs, per-item outputs, aggregate metrics, and model-release records
- Reproducible scorecards for quality, calibration, latency, memory, cost, and privacy
- Perceptual-hash and thumbnail providers
- Apple Vision OCR/document provider
- Local text-embedding and image-text-embedding provider baselines
- Optional cloud embedding and VLM challengers
- Calibrated sensitive-media cascade with a non-cloud fallback
- Bounded personal pilot notes and model-selection ADRs

Acceptance:

- A provider cannot be selected without a reproducible evaluation run and exact revision/configuration identity.
- Codex can run the complete pipeline from evidence coverage through benchmark/report without a UI or MCP dependency.
- Duplicate, document, visual retrieval, and sensitive-media workflows each have measured tier policies.
- Real pilots record failures and corrections without automatic mutation.
- Existing proposal, capability, transaction, and undo invariants remain unchanged.

## M8.1 - Execution and contract hardening

This is the active cursor inside M8. The canonical design is [`M8_EXECUTION_HARDENING.md`](M8_EXECUTION_HARDENING.md).

Deliver:

- Scan runs/generations with complete-versus-partial semantics, incremental hash reuse, stale-read rejection, and explicit cloud-placeholder hydration policy
- One baseline-index operation composed from durable catalog, hash, deterministic-media, relationship, and reporting stages
- Repository JSON Schemas and cross-language fixtures for provider, workflow, run, query, organization, review, and evaluation boundaries
- Provider resource declarations and an engine-owned persistence path with short atomic completion transactions
- Immutable completed artifacts and workflow releases; model releases remain pinned
- Content-scoped reuse for byte-derived evidence with occurrence-scoped path and organization context
- Resource profiles, byte-bounded queues, backpressure, memory-pressure response, and explicit complexity ceilings
- Bounded image/document decoding and safe perceptual-hash candidate generation
- Cursor-based summary tools for coverage, failures, facets, duplicate groups, and representative samples
- Persistent supervised local-model workers and heartbeat/lease recovery
- A minimal typed `RunSpec` compiler over existing durable work, stopping before approval
- Failure, concurrency, stale-input, migration, resource-limit, and contract tests

Acceptance:

- An incomplete or failed traversal cannot mark unseen files missing.
- Repeating an unchanged baseline index performs only bounded observation writes and no duplicate expensive work.
- A provider cannot write SQLite, and malformed or oversized output cannot partially complete an item.
- Every completed evidence item is attributable, immutable, and committed atomically with its provenance, vector, attempt, measurements, and terminal state.
- Resource admission respects item/byte/memory/complexity budgets and preserves completed progress after interruption.
- Codex can request several dependent workflows with one `RunSpec`, receive bounded summaries, and inspect details through stable handles.
- The first real personal pilot may begin after the safe-indexing, contract, persistence, resource, decode, and summary subset passes focused tests.

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src
for skill in skills/*; do
  python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py "$skill"
done
git diff --check
git status --short
```
