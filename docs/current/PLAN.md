# Active Release-Candidate Plan

**Status:** Active

**Branch:** `m8-headless-codex-pipeline-lab`

**Goal:** Deliver a hardened, usable, headless PFI release candidate without downloading large models or adding MCP, SwiftUI, managed-vault storage, or distributed services.

This is the repository’s only release-candidate implementation checklist. [`../ARCHITECTURE.md`](../ARCHITECTURE.md) is the implemented technical authority; [`STATUS.md`](STATUS.md) records validation, risks, and deliberate external work. The retired M8 RFC remains in `docs/archive` as historical design input.

## Completed foundation

- [x] Canonical SQLite ledger, ordered migrations, diagnostics, backup, and export
- [x] Selected-root catalog, SHA-256, text extraction, FTS5, and exact duplicates
- [x] Versioned evidence, corrections, taxonomies, provenance, and relationships
- [x] Durable jobs, attempts, leases, provider registry, and escalation policies
- [x] Typed `QuerySpec` and `OrganizationSpec`, immutable selections, and saved-rule shadows
- [x] Capability-bound move/copy/quarantine, journal, recovery inspection, and undo
- [x] Evaluation sets, model releases, metrics, scorecards, and benchmark isolation
- [x] Deterministic thumbnails/dHash/pHash, native Vision OCR, and optional pinned model/cloud provider scaffolds
- [x] Bounded documentation-authority cleanup: one active plan and concise status ledger

## RC1 — Safe baseline indexing

- [x] Add durable scan generations with `running`, `complete`, `partial`, `failed`, and `cancelled` states
- [x] Track occurrences with `last_seen_scan_id`; remove whole-run `seen_ids` and large `NOT IN` disappearance updates
- [x] Mark unseen occurrences missing only after a complete traversal
- [x] Record materialization state and require `local_only`, `allow_download`, or `require_approval` hydration policy
- [x] Page hash candidates and checkpoint without loading the whole candidate set
- [x] Compare pre/post fingerprints around every content read and reject stale results
- [x] Preserve SHA/evidence reuse for unchanged bytes and support bounded audit rehashing
- [x] Add one resumable baseline-index command covering scan, hash, media fingerprints, duplicate relationships, and summary
- [x] Test incomplete traversal, cancellation, file mutation, idempotent rerun, restart, and migration from schema v8

Acceptance:

- A partial traversal cannot make unseen files missing.
- An unchanged rerun performs no duplicate expensive work.
- The composite command resumes durable stages and returns stable stage/run handles.

**RC1 result:** schema v10 persists bounded pipeline runs, stages, and attempt history. `pfi index ROOT` composes catalog, paged hashing, deterministic media fingerprints, exact/near relationships, and a compact summary; `pfi index --resume RUN_ID` retries only incomplete work. Media applicability and pairwise work have explicit refusal ceilings.

## RC2 — Contracts, immutable evidence, and content reuse

- [x] Add repository-owned JSON Schemas and shared valid/invalid fixtures for provider manifests, requests/results, workflows, `RunSpec`, `QuerySpec`, `OrganizationSpec`, review, and evaluation boundaries
- [x] Validate external/provider payload versions, evidence kinds, sizes, finite numbers, and required fields before persistence
- [x] Make workflow releases immutable and bind jobs/runs to resolved workflow, provider/model release, configuration, and input identities
- [x] Route canonical writes through engine services; providers never open SQLite
- [x] Commit artifact, vector, provenance, measurements, attempt, and item completion in one explicit transaction
- [x] Make completed artifacts append-only; exact retries reuse identity and changed results create new generations
- [x] Add canonical content identities and reuse byte-derived evidence across identical occurrences
- [x] Keep path, filesystem, correction, selection, and organization context occurrence-scoped
- [x] Consolidate legacy vector storage into artifact-bound vectors and keep derived indexes rebuildable
- [x] Test malformed providers, atomic rollback at every completion step, immutable releases, content reuse, and ledger export

Acceptance:

- No malformed result or induced failure can leave partial completed evidence.
- Identical bytes reuse content evidence without conflating their paths or organization state.
- Python, Swift, and command providers satisfy the same versioned boundary fixtures.

## RC3 — Resource and complexity governance

- [x] Add resource classes for catalog, disk stream, image decode, local model, native ANE/Core ML, cloud, and database writer
- [x] Add `interactive`, `balanced`, and `overnight` budget profiles
- [x] Bound synchronous/persistent-worker queues by item count and estimated bytes
- [x] Admit work using declared peak memory, available-memory, thermal, and low-power refusal/pause hooks; persist observed worker memory
- [x] Keep SQLite writes serialized and transactions short; keep file/model/network work outside transactions
- [x] Bound image pixels, PDF pages, extracted bytes, DOCX expansion, provider output, and review rows
- [x] Replace file-count-only pHash refusal with an explicit pairwise-comparison budget
- [x] Add vector count/byte/latency measurement and retain a bounded-memory linear top-k search until an ANN threshold is actually exceeded
- [x] Test resource refusal, backpressure, queue bounds, oversized media/documents, and pairwise complexity limits

Acceptance:

- Independent work cannot bypass the active resource budget.
- An interactive run remains bounded and retains committed progress after refusal or process death.

## RC4 — Persistent workers and agent orchestration

- [x] Add a supervised framed-JSONL worker protocol that loads one pinned model release once
- [x] Support bounded batches, per-item results, heartbeat, timeout, restart-on-next-work, unload, and observed resource reporting
- [x] Prove the protocol with a lightweight deterministic/stub provider; do not download large weights
- [x] Add a versioned `RunSpec` with roots, index profile, workflows, resource profile, limits, failure policy, and `stop_before`
- [x] Compile `RunSpec` into the required durable baseline-stage and workflow-job handles without general DAG features
- [x] Keep multi-root parent runs read-only and each organization proposal single-root
- [x] Add summary/cursor commands for job state, evidence coverage, selection facets, duplicate groups, failures, and representative samples
- [x] Enforce row/byte limits, explicit truncation, stable cursors, compact artifact handles, and streaming portable export
- [x] Update repository skills to use the composite index, run orchestration, and summary-first inspection

Acceptance:

- One bounded `RunSpec` can drive several dependent workflows and stop before approval.
- Worker death and lease expiry resume without repeating completed items.
- Agent-facing responses remain bounded while preserving drill-down through stable handles.

**RC2–RC4 checkpoint:** schema v14 now enforces immutable releases/evidence, content-level reuse, artifact-bound vectors, resource admission, a persistent JSONL fixture runtime, bounded summaries, and baseline/workflow `RunSpec` composition. Broader evaluation/query/proposal compilation remains intentionally unchecked above until RC5 acceptance proves the exact composition needed.

## RC5 — Release-candidate acceptance

- [x] Build generated disposable stress/fixture coverage for files, exact duplicates, similar images, documents, oversized inputs, unreadable traversal, and controlled mid-run mutation
- [x] Add failure-injection coverage for scan, provider, persistence, worker, migration, resource, and pagination boundaries
- [x] Run an end-to-end disposable demonstration: baseline index → enrichment → search → immutable selection → organization proposal → reviewed capability → mutation → undo
- [x] Verify repeated baseline and enrichment runs reuse completed work
- [x] Run full tests, source compilation, skill validation, schema-fixture validation, ledger diagnostics, and diff checks
- [x] Reconcile [`ARCHITECTURE.md`](../ARCHITECTURE.md) with implemented reality and render the single final architecture PDF
- [x] Make README and Quickstart match verified commands exactly
- [x] Record completed versus external/model-dependent work in Status and Changelog
- [x] Remove or retire the temporary M8 design RFC after its surviving content is incorporated into final architecture
- [x] Finish with a clean branch and legible milestone commits

Acceptance:

- Every goal requirement has direct test, command, schema, ledger, or rendered-document evidence.
- Remaining work is limited to real model downloads/calibration, private-corpus evaluation, broader field testing, or explicitly deferred product surfaces.

**RC5 result:** 62 tests, 18 contract fixtures, four repository skills, two Swift provider packages, the disposable lifecycle demo, fresh schema-v14 diagnostics, copied schema-v8 migration diagnostics, source compilation, PDF validation, and diff checks passed. See [`ACCEPTANCE.md`](ACCEPTANCE.md) for the requirement-to-evidence map.

## Explicit deferrals

- Large model downloads or conversions
- Paid cloud calls or credentialed benchmarking
- Private personal-corpus processing
- MCP, SwiftUI, menu-bar UI, or consumer onboarding
- Managed MediaVault storage or Photos-library mutation
- General DAG language, HTTP sidecars, daemon fleet, or distributed execution
- Permanent deletion, overwrite, or unattended whole-Mac organization

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src
for skill_dir in skills/*; do
  python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py "$skill_dir"
done
git diff --check
git status --short
```
