# Architecture

## Purpose

This repository is the smallest useful implementation of the shared RoteOrganizerMac and MediaVault architecture. It optimizes for personal use through agents before investing in a native UI.

The active target design is [`current/M8_EXECUTION_HARDENING.md`](current/M8_EXECUTION_HARDENING.md). Sections described there as target work are not yet implementation claims.

## Authority order

1. SQLite ledger and transaction state
2. Immutable selection and proposal contracts
3. Versioned evidence artifacts
4. Model or agent explanations

The filesystem remains the byte source. A model result never silently becomes file state.

## Layers

```text
Skills: index | enrich | search | organize
                    ↓
JSON CLI | stable IDs | bounded summaries | RunSpec
                    ↓
Durable stages/jobs → resource governor → validated providers
                    ↓
One engine-owned writer
                    ↓
SQLite: scan runs, roots, occurrences, content, artifacts,
        vectors, jobs, runs, selections, proposals, operations
                    ↓
Selected filesystem roots
```

## Identity

- `file_id` is the durable application identity.
- `(device, inode)` provides best-effort rename continuity on the same volume.
- `relative_path` is a location, not identity.
- SHA-256 is byte-content identity.
- Evidence keys include provider, model, version, configuration hash, and input hash.
- Byte-derived evidence is reusable at content scope; path, filesystem, and organization context remains occurrence-scoped.

This v0.1 does not yet provide the full media `asset → resources → objects → source occurrences` graph. That belongs in the managed-vault extension.

## Ledger lifecycle

The database advances through contiguous, forward-only migrations recorded in `schema_migrations`. Opening a newer ledger with older code is refused. Maintenance is part of the product contract:

- `doctor` checks canonical tables, derived FTS state, interrupted work, referenced paths, and lightweight file drift.
- `ledger-backup` uses SQLite's online backup API, verifies integrity, hashes the result, and records it.
- `ledger-export` emits portable JSON while deliberately omitting binary vector payloads.
- `rebuild-fts` reconstructs the derived text index from canonical file and artifact records.

Backups and exports are recovery tools, not alternate authorities.

## Baseline indexing and reconciliation

The public baseline index is one operation composed from durable catalog, SHA-256, normalized-thumbnail, dHash/pHash, relationship, and reporting stages. Unchanged metadata fingerprints normally reuse content identity and byte-derived evidence. Content reads compare pre- and post-read fingerprints so a changing file cannot produce evidence under the wrong input identity.

Schema v9 implements a durable scan generation with terminal status, bounded checkpoints, worker lease, and explicit error details. Only a complete traversal may mark previously active occurrences missing through `last_scan_id`; permission/enumeration errors and cancellation retain prior catalog state. Expired scan leases can be recovered without discarding committed checkpoints.

Schema v10 implements the parent baseline operation as six fixed stages: catalog, hash, exact relationships, media fingerprints, near relationships, and summary. Each run and stage has a stable handle, state, current child handle, and append-only attempt history. Resume preserves completed stages, adopts live scan/job handles, and retries an incomplete stage plus its downstream summaries. This is deliberately a fixed pipeline, not a general DAG.

Hash candidates are keyset-paged. Every hash compares catalog identity before reading and filesystem identity before and after the streamed read. Unchanged hashes are reused, bounded audit rehashes are available, and stale reads never commit a digest. Materialization state and the `local_only`, `allow_download`, or `require_approval` policy prevent a catalog pass from silently hydrating an offline item.

## Evidence knowledge layer

A workflow declares evidence requirements independently of a particular worker. Coverage compares each active file with those requirements using applicability, input identity, artifact status, age, confidence, and optional provider constraints. This produces an explicit work queue precursor rather than treating “some metadata exists” as readiness.

User corrections are a separate authority layer and preserve the model record they override. Taxonomies are immutable by name and version. Relationships retain type, authority, provider/model version, confidence, review status, payload, and optional supporting artifact. Exact and inferred claims therefore cannot be accidentally conflated.

Completed evidence is append-only. An identical retry may reuse identity; changed output, input, release, or configuration creates another generation. Workflow releases resolve immutable provider/model/configuration identities before execution. Current-value projections are derived conveniences rather than rewritten history.

## Resumable execution and providers

Coverage needs become durable `job_items`; each processing attempt records its provider, worker, tier, request, result or error, and time. A worker claims one item with an expiring lease. Completed items are never repeated when the job resumes, while an expired lease can be explicitly returned to the queue.

Providers advertise capabilities and use one of three adapters:

- `builtin-text` for the bundled deterministic extractors.
- `command-json` for a trusted local executable receiving one JSON request on standard input and returning one evidence result.
- `external-agent` for bounded work exported to Codex, Claude, a VLM, or another reviewer and later imported as JSONL.

Versioned escalation policies choose eligible providers by evidence kind and advance on ambiguity, low confidence, or exhausted retries. Eligibility does not itself grant concurrency. A resource governor admits work according to resource class, budget profile, item/byte/memory/complexity ceilings, measured peak usage, and host pressure.

Providers never write SQLite. They accept schema-validated JSON and return a schema-validated result envelope. The engine performs I/O and inference outside database transactions, then atomically commits the artifact, vector, provenance, attempt, measurements, and terminal job-item state through one writer path. Cheap catalog rows use bounded microbatches; expensive provider results checkpoint per item or small batch.

Persistent supervised local-model workers may keep one pinned release loaded and process bounded batches through framed JSONL. Heartbeats, timeouts, restart, and unload behavior remain part of the durable job contract. Python, Swift/Vision/Core ML, and cloud adapters share this boundary; only the engine owns canonical state.

## Resource and complexity bounds

Initial resource classes separate catalog enumeration, disk streaming, image decode, local model, native ANE/Core ML, cloud, and database writes. Interactive, balanced, and overnight profiles vary throughput without removing hard limits. Queues are bounded by both items and bytes, and new work pauses under unsafe memory pressure or thermal state.

Potentially superlinear work declares its estimate before execution. Perceptual-hash matching now refuses work above an explicit comparison count as its first guard; bounded candidate generation before exact Hamming checks remains RC3 work. Vector search remains a measured linear baseline until a rebuildable ANN index is justified. Image pixels, PDF pages, extracted bytes, archive expansion, and report output ceilings remain RC3 work.

## Typed intent compiler

Agents translate niche natural-language requests into versioned data contracts; they do not assemble filesystem calls. `QuerySpec` evaluates explicit include/exclude predicates over paths, metadata, current evidence, corrections, and relationships. The resulting immutable selection is reused when both the normalized spec and filesystem snapshot are unchanged. A changed result creates a new selection and an inspectable added/removed diff.

`OrganizationSpec` applies ordered destination rules to one selection with explicit ambiguity and unmatched policies. The compiler preserves the selection snapshot's expected file identity and produces the same plan hash for unchanged input. Saved rules bind both specs; shadow runs persist projected action diffs but never create a proposal or mutate files.

## Typed run orchestration

A small versioned `RunSpec` lets an agent request baseline indexing and several workflows across bounded roots with one resource profile, hard limits, and failure policy. It compiles into existing stage, job, evaluation, selection, and proposal IDs. Dependencies remain sequential; the governor may batch eligible independent work. Multi-root parent runs are allowed, but organization proposals stay single-root and all runs stop before approval.

PFI does not need a general DAG language in M8.

## Mutation capabilities and recovery

Mutation has four separate gates: an immutable selection, an exact plan, live preflight, and a persisted capability. The capability is single-use and binds proposal, plan hash, actor, effects, root, maximum items/bytes, and expiration. Execution atomically consumes it while acquiring a root mutation lock and journaling every intended operation before the first filesystem call.

Moves stay inside the registered root. Copies are hashed after writing and cataloged as new file identities. Quarantine uses an engine-controlled private state directory; cross-volume quarantine copies are verified before the source is removed. Undo rechecks destination metadata and SHA-256 before restoring a move/quarantine or removing only the copy created by that transaction. Partial state retains a root lock and exposes filesystem facts through `transaction-recovery`.

## Agent tools

The CLI follows the useful parts of Rote's tool contract:

- compact JSON
- stable handles
- row/byte-bounded summaries with cursors and explicit truncation
- deterministic aggregates, facets, and representative samples before item-level drill-down
- read-heavy inspection
- `NeedMoreContext` represented operationally as missing evidence or an ambiguous selection
- model-generated proposals rather than model-executed mutations
- exact plan-hash approval

## Safety

Search, hashing, extraction, embeddings, and classification are non-mutating. Organization is limited to same-root moves, refuses overwrite, journals intent before mutation, revalidates file identity, and supports undo only when the moved destination remains unchanged.
