# M8 Execution Hardening

**Status:** Retired design RFC; retained for historical context\
**Updated:** August 29, 2026\
**Operating mode:** Headless, Codex-operated, selected-root only\
**PFI:** Personal File Intelligence\
**Implementation authority:** [`../ARCHITECTURE.md`](../ARCHITECTURE.md)

> This RFC guided the M8 implementation. It is no longer active authority; statements below distinguish the repository state as it existed when the RFC was written from its then-proposed target.

## Executive decision

PFI already has the correct product boundary: agents interpret intent, providers produce attributable evidence, SQLite preserves durable state, and only reviewed capabilities authorize filesystem changes. The next risk is not choosing an embedding model that is ten percent better. It is allowing scanning, model execution, database writes, or agent output to become unbounded, ambiguous, or difficult to resume.

Before downloading more model weights or running a large personal corpus, harden the execution substrate. The smallest professional version is:

1. One public baseline-index operation composed of durable internal stages.
2. Incremental reconciliation that neither rehashes unchanged bytes nor marks files missing after an incomplete traversal.
3. One engine-owned SQLite writer and short atomic completion transactions.
4. Strict, language-neutral contracts at every provider boundary.
5. Immutable completed evidence, model releases, and workflow releases.
6. Content-scoped reuse for byte-derived evidence and file-scoped records for location context.
7. A conservative resource governor with byte-bounded queues and explicit complexity limits.
8. A small `RunSpec` compiler over existing jobs, not a general-purpose DAG engine.
9. Summary-first agent tools that return handles, counts, facets, and bounded samples instead of ledger dumps.

This keeps the system usable from Codex now and preserves a clean path to Swift/Core ML, MCP, and a native product later.

## What is implemented and what is target work

The distinction matters. This document records the target design; it does not claim that each boundary already exists.

| Area | Current repository state | M8 hardening target |
|---|---|---|
| Catalog scan | Streams the tree and commits catalog rows in batches | Scan generations, explicit partial status, pagination, iCloud materialization policy, pre/post-read validation |
| Content hash | Streams SHA-256 and reuses it when size and modification time match | Central baseline stage, audit sampling, stale-read rejection, content identity reuse |
| Media baseline | EXIF-aware thumbnail and deterministic dHash/pHash providers exist | Bounded decode path, automatic applicability, relationship limits and indexed candidate generation |
| Provider execution | Durable items, attempts, leases, and JSON-command adapters exist | Shared JSON Schemas, declared resource requirements, persistent supervised workers, heartbeat recovery |
| Evidence persistence | Versioned artifacts and artifact-bound vectors exist | One explicit completion transaction, immutable completed artifacts, content-versus-occurrence scope |
| Workflows | Versioned names exist, but re-registering can replace a version | Immutable workflow releases bound to resolved provider/model releases and configuration hashes |
| Similarity | pHash comparison is pairwise; vectors are linearly scanned | Hard comparison ceilings first; rebuildable indexed candidates only when benchmarks justify them |
| Agent interface | Rich commands and stable IDs exist | Cursor-based summaries, byte/row limits, representative samples, and typed `RunSpec` orchestration |
| Native integration | Swift Vision provider proves cross-language execution | Swift helpers behind the same contracts; no second ledger writer or duplicate business logic |

## Operating architecture

```text
Codex / Claude
  └─ repository skills and typed CLI commands
       └─ RunSpec compiler
            └─ durable stages and jobs
                 └─ resource governor
                      ├─ catalog and disk-stream workers
                      ├─ bounded image/document decoders
                      ├─ persistent local-model workers
                      ├─ native Swift/Vision/Core ML workers
                      ├─ explicit cloud providers
                      └─ bounded agent/human review
                           ↓
                    validated result envelopes
                           ↓
                 one engine-owned SQLite writer
                           ↓
              versioned evidence and run ledger
                           ↓
          QuerySpec → selection → OrganizationSpec
                           ↓
          preflight → exact capability → transaction
```

Four rules control the whole design:

- Dependency completion makes work *eligible*; the resource governor decides whether it may run now.
- Providers compute results but never write SQLite directly.
- Expensive work is checkpointed at item or small-batch boundaries, not held until an entire run finishes.
- The agent receives bounded summaries by default and asks for detail through stable handles.

## 1. Baseline indexing is one operation with durable stages

The user-facing concept should be one centralized baseline-index workflow, owned by the indexing skill. Internally it should remain decomposed so it can resume and avoid duplicate work:

```text
catalog reconcile
  → hash missing or changed content
  → create bounded thumbnails and dHash/pHash for applicable media
  → maintain exact and near-duplicate relationships
  → emit coverage, drift, and failure summary
```

SHA-256 and perceptual hashes belong to baseline indexing even though they are technically derived evidence. They are cheap, deterministic primitives used by nearly every later workflow. A perceptual hash is not an ML model: it is a compact deterministic visual fingerprint. It is useful for resized, recompressed, or lightly transformed variants; it does not replace SHA-256 or semantic embeddings.

The public target may become a command such as:

```sh
bin/pfi index ROOT --profile baseline --budget interactive
```

Until that composite command exists, `scan`, `hash`, and the media-evidence workflow remain the implementation pieces. The skill should hide that mechanical sequence from the user.

### Stage behavior

| Stage | Always cheap? | Durable checkpoint | Reuse rule |
|---|---:|---|---|
| Catalog reconcile | Yes | Catalog batch | Same observed occurrence updates `last_seen_scan_id` |
| SHA-256 | Usually | Per file or small batch | Reuse when trusted metadata fingerprint is unchanged |
| Thumbnail | Yes for applicable images | Per content identity | Reuse for the same bytes and normalization release |
| dHash/pHash | Yes for thumbnails | Per content identity | Reuse for the same normalized-thumbnail artifact |
| Relationship maintenance | Potentially expensive | Bounded shard/bucket | Rebuild or extend from current hash evidence |

## 2. Incremental scan semantics

### Normal unchanged-file path

Use stable occurrence identity where available and a metadata fingerprint containing at least size and modification time. When the fingerprint is unchanged, reuse the prior SHA-256 and byte-derived evidence. Update only the scan-generation marker and genuinely changed filesystem fields; do not rewrite FTS rows or evidence records merely because a path was observed again.

Metadata is an optimization, not cryptographic proof. Add an optional audit mode that rehashes a bounded random or age-based sample. If an audit finds drift, invalidate the assumption and schedule the affected scope for rehashing.

### Safe content reads

Every hash, decode, or extraction that depends on current bytes must:

1. Capture a pre-read stat/fingerprint.
2. Stream or decode with explicit input limits.
3. Capture a post-read stat/fingerprint.
4. Discard the result and reschedule if the file changed during the read.

This prevents a result from being labeled with an input identity it did not actually observe.

### Scan generations and incomplete traversals

Each traversal gets a durable `scan_id` and terminal status: `complete`, `partial`, `failed`, or `cancelled`. Every observed file stores `last_seen_scan_id`. Only a *complete* traversal may mark previously active occurrences missing. Permission failures, directory-enumeration errors, unavailable volumes, cancellation, or cloud-materialization failures must produce `partial` and must not trigger mass disappearance.

This replaces large in-memory `seen_ids` collections and giant `NOT IN (...)` updates. It also makes interruption behavior explainable.

### iCloud and remote placeholders

Record materialization state separately from file identity. Every run declares one hydration policy:

- `local_only`: observe metadata and skip content work that would download bytes.
- `allow_download`: content stages may hydrate within byte/time budgets.
- `require_approval`: return a bounded hydration proposal before downloading.

A metadata scan never silently downloads an iCloud placeholder. A skipped placeholder is not a failed model result; it is an explicit materialization prerequisite.

## 3. Evidence scope, identity, and versioning

PFI must distinguish a file occurrence from its bytes:

- **Occurrence-scoped:** path, root, filename, filesystem dates, tags, quarantine state, and user organization context.
- **Content-scoped:** SHA-256 identity, normalized thumbnail, OCR of immutable bytes, deterministic hashes, embeddings, and most byte-derived classifications.
- **Run-scoped:** attempts, costs, latency, resource measurements, warnings, and evaluation predictions.

Two files with the same SHA-256 should not require duplicate OCR or embeddings. A later schema migration should allow byte-derived artifacts to reference a canonical content identity while preserving occurrence-level provenance. If metadata or path context affects a classifier, that result remains occurrence-scoped and declares those inputs explicitly.

Ledger versioning means one forward-migrated database with historical records—not a new database per scan and not wholesale invalidation of old evidence. Current projections may change; completed historical facts do not.

### Plain-language guarantees

- **Atomic:** the related completion rows appear together, or none of them appear.
- **Idempotent:** repeating the same command or importing the same result does not corrupt state or create contradictory duplicates.
- **Immutable:** a completed historical result is never edited into meaning something else; a changed result creates a new generation.
- **Pinned:** a run resolves an exact workflow, provider/model release, configuration, and input identity before execution.

## 4. Contract boundary

JSON remains the transport contract because Python, Swift, shell tools, cloud adapters, Codex, and Claude can all produce and validate it. JSON alone is not validation.

Add repository-owned JSON Schemas for at least:

- provider manifest and resource declaration
- provider request and result envelope
- workflow release and resolved requirements
- `RunSpec`
- `QuerySpec` and `OrganizationSpec`
- external review request/result
- evaluation import/export

The same fixture corpus must validate in every implementation:

- Python may use Pydantic or generated/dataclass models for ergonomics.
- Swift may use `Codable` plus JSON Schema validation at the process boundary.
- SQLite `CHECK`, `NOT NULL`, `UNIQUE`, and foreign-key constraints remain the final storage guard.

No language-specific model object crosses the boundary. Provider standard output contains exactly one result envelope or a framed JSONL stream; diagnostics go to standard error. Unknown required fields, wrong versions, non-finite numbers, oversized payloads, and undeclared evidence kinds fail before any ledger write.

### Minimum provider declaration

Each immutable provider/model release declares:

```json
{
  "resource_class": "local_model",
  "supports_batch": true,
  "max_batch_items": 16,
  "max_batch_input_bytes": 67108864,
  "estimated_model_bytes": 1200000000,
  "estimated_peak_item_bytes": 64000000,
  "timeout_seconds": 300,
  "checkpoint_granularity": "item",
  "exclusive_resources": ["gpu-heavy"],
  "privacy": "local"
}
```

These values are admission hints, not trusted truth. Benchmarked peak memory and latency override optimistic declarations.

## 5. SQLite ownership, batching, and atomic completion

SQLite remains the correct authority for a personal Mac application. Use WAL mode, foreign keys, a busy timeout, short explicit write transactions, and one engine-owned writer path. Concurrent readers are fine. Providers never open the canonical database.

There are two intentionally different persistence patterns:

### Cheap catalog work

Accumulate a bounded batch—initially about 250–1,000 rows or 0.5–2 seconds, whichever comes first—and commit. The queue is bounded by both item count and estimated bytes. This amortizes transaction overhead without retaining the whole tree in memory.

### Expensive provider work

1. Claim a durable item in a short transaction.
2. Perform file I/O or model inference outside the transaction.
3. Validate the result envelope and revalidate the input identity.
4. In one short completion transaction, insert the artifact, vector payload, provenance edges, attempt result, resource measurements, and terminal job-item state.
5. Commit immediately; on any failure, roll back all of those completion rows.

Never hold a database transaction open during hashing, decoding, model loading, inference, network access, or agent review. Never retain an entire long run’s results in RAM before persisting them.

Completed evidence is append-only. Exact repeat imports may reuse the existing artifact identity. A different result, model release, configuration, or input identity creates a new artifact generation and updates a derived “current” projection; it does not overwrite the prior artifact.

## 6. Resource governor and backpressure

Parallelism is not inferred merely because two graph nodes are independent. The engine admits eligible work according to a run budget, resource class, device state, observed peak usage, and queue pressure.

Initial resource classes:

- `catalog`: directory enumeration and metadata reads
- `disk_stream`: hashing and sequential extraction
- `image_decode`: thumbnail or page rasterization
- `local_model`: Python/MPS or MLX model inference
- `native_ane`: Vision/Core ML execution
- `cloud`: explicitly approved network calls
- `db_writer`: the single canonical commit path

Initial policies:

- `interactive`: preserve responsiveness; one heavy model resident; conservative disk/decode concurrency; pause admission on memory pressure or thermal degradation.
- `balanced`: use spare capacity while the owner is not actively demanding latency.
- `overnight`: larger batches and more queued work, but the same memory, byte, privacy, and complexity ceilings.

Apple silicon uses unified memory. “GPU memory” is not a separate unlimited pool; model weights, tensors, decoders, Python, and the rest of macOS compete for the same physical memory. Therefore:

- reserve a host-memory safety margin;
- admit at most one unmeasured heavy model at a time;
- batch within declared item and byte ceilings;
- use bounded producer/consumer queues;
- unload or restart workers after pressure, leaks, or a run boundary;
- stop admitting work when memory pressure, thermal state, or low-power policy requires it;
- prefer lower concurrency to swapping, UI stalls, or process death.

No workflow may use unbounded task creation, unbounded `gather`, or an unbounded in-memory result list.

### Persistent model workers

Repeatedly starting Python and loading weights per item is the wrong performance target. The first practical runtime is a supervised local worker using framed JSONL:

1. Load one pinned model release once.
2. Advertise readiness and observed memory.
3. Accept bounded batches.
4. Emit per-item results so progress is durable.
5. Send heartbeats while a lease is active.
6. Restart cleanly after a crash, timeout, memory-pressure event, or release change.

An HTTP sidecar, daemon fleet, or distributed scheduler is not required for M8.

## 7. Complexity guardrails

Every potentially superlinear operation declares a calculable work estimate and refuses or shards work above the active budget.

### Perceptual-hash relationships

A naive all-pairs comparison is `n(n-1)/2`. Ten thousand images mean 49,995,000 comparisons even though “10,000 files” sounds bounded. Replace a file-count-only cap with `max_pairwise_comparisons`. Near term, use hash-prefix buckets or a BK-tree to produce candidates and exact Hamming distance for final verification.

### Vector retrieval

The current in-process linear scan is acceptable for proving a personal corpus. Measure vector count, dimensions, bytes loaded, and query latency. Add a rebuildable ANN index such as sqlite-vec or HNSW only after a documented threshold is exceeded. SQLite and immutable vector artifacts remain authoritative.

### Images and documents

Decode bounded thumbnails or selected PDF pages; never call a whole-file byte fallback without a size ceiling. Record skipped/oversized outcomes so escalation is explicit. Page count, pixel count, decompressed dimensions, archive expansion, and extracted-text bytes all need limits.

### Queries and reports

Avoid per-file evidence queries and whole-result materialization. Use set-oriented SQL, pagination, facets, and bounded representative sampling. Large exports go to content-hashed artifacts and return a handle.

## 8. `RunSpec`: small orchestration, not a workflow language project

The agent should not manually invoke four skills for every multi-stage request. It authors one validated `RunSpec`; PFI expands it into existing scans, jobs, evaluations, selections, and proposals.

```json
{
  "schema_version": 1,
  "roots": ["root_123", "root_456"],
  "index_profile": "full-baseline",
  "workflows": ["documents@1", "visual-retrieval@1"],
  "budget_profile": "interactive",
  "limits": {
    "max_files": 5000,
    "max_input_bytes": 10737418240,
    "max_pairwise_comparisons": 2000000
  },
  "failure_policy": "continue-independent",
  "stop_before": "approval"
}
```

The compiled run records stable IDs for every stage, job, selection, evaluation, and proposal. Declared dependencies execute in order. Eligible independent items may be batched, but only the resource governor grants concurrency. One parent run may span several roots; each organization proposal remains single-root to preserve the mutation boundary.

Do not add arbitrary loops, user code, dynamic graph mutation, or a general DSL in M8. When the agent needs a novel plan, it composes supported stages into another typed `RunSpec`.

## 9. Agent-facing, token-efficient inspection

The agent should reason over summaries and retrieve exceptions—not serialize the ledger into the prompt. Add bounded commands or modes for:

- run status and resource/cost summary
- selection profile with counts, bytes, types, and date ranges
- evidence coverage grouped by state and reason
- facet counts and top labels
- duplicate-group summary
- failures and abstentions with cursors
- representative samples and outliers
- explain-one-file provenance
- exact artifact export by stable handle

Every response declares truncation, row count, byte count, and a continuation cursor when applicable. Contact sheets or deterministic SQL aggregates can compress thousands of observations before any cloud model sees them. This reduces tokens without hiding the evidence needed for a decision.

## 10. Python, Swift, and one authority

Do not rewrite PFI in Swift during M8. Python remains useful for orchestration and the model ecosystem. Its largest current costs are repeated process/model startup, poor batching, unbounded materialization, and avoidable decoding—not the language itself.

Use Swift selectively when Apple frameworks materially help:

- `FileManager.DirectoryEnumerator`, resource keys, bookmarks, and coordinated iCloud access
- FSEvents for later change observation
- ImageIO thumbnail decoding without full-resolution materialization
- Vision and Core ML inference
- thermal, memory-pressure, and low-power signals
- the eventual native product surface

Swift helpers and Python workers obey the same JSON contracts. During this phase the Python engine is the only SQLite writer. A future Swift engine may become authority through a deliberate migration, never through concurrent dual writes or a second ledger.

## 11. Failure and contract test matrix

Hardening is complete only when automated tests cover at least:

- crash after claim, after provider compute, and between each completion write;
- provider death, timeout, malformed output, oversized output, and non-finite values;
- lease heartbeat, expiry, recovery, and idempotent replay;
- file change during hash/decode/inference;
- incomplete traversal that must not mark unseen files missing;
- repeated unchanged scan that performs minimal writes and no duplicate work;
- iCloud placeholder behavior under each hydration policy;
- bounded queue behavior and resource-limit refusal;
- pairwise-comparison ceiling and oversized document/image refusal;
- immutable artifact/workflow/model-release behavior;
- content-level evidence reuse across duplicate occurrences;
- migration backup, upgrade, rollback-on-failure, and newer-schema refusal;
- summary pagination, cursor stability, row limits, and byte limits;
- unchanged mutation safety, capability, journal, and undo tests.

## 12. Delivery order

Implement in this order before broad model benchmarking:

1. Scan runs/generations, `complete` versus `partial` semantics, paginated hashing, pre/post-read checks, and iCloud hydration policy.
2. Repository JSON Schemas, shared validation fixtures, and provider resource declarations.
3. Explicit atomic completion transaction and immutable completed evidence.
4. Immutable workflow releases bound to provider/model release and configuration identity.
5. Content-scoped byte evidence with occurrence-scoped context.
6. Resource profiles, byte-bounded queues, backpressure, and complexity ceilings.
7. Bounded ImageIO/Pillow decode path and safe near-duplicate candidate generation.
8. Compact summary/cursor commands for agent inspection.
9. Persistent supervised local-model workers with heartbeats and observed peak measurements.
10. Minimal `RunSpec` compiler over the existing durable jobs.
11. Failure, concurrency, stale-input, contract, migration, and output-bound tests.
12. Then create the bounded owner-labeled corpus and benchmark Nomic, SigLIP2, sensitive-media tiers, and cloud challengers.

The first usable checkpoint does not require all twelve items. After items 1–8 and their focused tests, PFI can safely index and inspect a bounded real folder. Items 9–11 make repeated enrichment professional and efficient. Item 12 selects models using evidence rather than enthusiasm.

## 13. Explicit deferrals

Do not build these as part of the hardening pass:

- MCP or a SwiftUI/menu-bar shell
- a managed MediaVault object store
- a general workflow/DAG language
- a long-running service mesh or HTTP model sidecars
- whole-Mac unattended indexing
- a custom vector database
- automatic destructive organization
- permanent model choices without the private corpus

MediaVault still contributes useful future concepts—asset/resource/source separation, protected originals, and worker isolation—but it does not override the referenced-root, one-ledger, resource-bounded plan for M8.

## 14. Lessons retained from earlier prototypes

- **Rote Organizer:** retain streamed hashing, cancellation, bounded autorelease pools, and explicit model gating; reject unstable process-local hashes, whole-tree arrays, CPU-count-based disk concurrency, and whole-manifest rewrites.
- **Gemini Organizer:** retain dirty checks, lazy models, and explicit caps; reject scan/extract/embed coupling, ever-growing candidate lists, per-file commits through separate connections, path-as-identity, full-vector loads, and non-atomic mutation.
- **File Scanner:** retain schema-first requests and plan revision; reject hashing every file every scan and rewriting an in-memory manifest as the authority.
- **MediaVault:** retain the distinction among byte objects, logical assets, resources, and source occurrences; defer managed storage and HTTP/process topology until referenced-root pipelines justify them.

## Definition of success

Codex can say, “For these roots, complete the baseline index, run document and visual-retrieval evidence under the interactive budget, show me missing or ambiguous cases, find the requested files, and propose organization.” PFI then:

- reuses current work;
- refuses unbounded work;
- stays responsive;
- checkpoints continuously;
- records exact inputs, releases, costs, and failures;
- returns compact inspectable summaries;
- creates immutable selections and proposals;
- stops before approval;
- survives interruption without corrupting or forgetting completed work.

That is the durable advantage over a one-off desktop-agent skill: not merely better recognition, but accumulated evidence, controlled computation, repeatable intent, and recoverable action.
