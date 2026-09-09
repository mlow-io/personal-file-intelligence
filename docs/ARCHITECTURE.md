# Architecture

## Purpose

This repository is the hardened headless implementation of the shared RoteOrganizerMac and MediaVault direction. It optimizes for useful personal operation through Codex, Claude, scripts, and the JSON CLI before investing in a native UI.

This document describes the implemented schema-v23 headless system. The retired M8 design RFC is historical context, not active authority; [`current/PLAN.md`](current/PLAN.md) and [`current/STATUS.md`](current/STATUS.md) record completion evidence and deliberate post-release work.

## Authority order

1. SQLite ledger and transaction state
2. Immutable selection and proposal contracts
3. Versioned evidence artifacts
4. Model or agent explanations

The filesystem remains the byte source. A model result never silently becomes file state.

## Layers

```text
Skills: index | enrich | search | cluster | organize
                    ↓
JSON CLI | stable IDs | bounded summaries | RunSpec
                    ↓
Durable stages/jobs → resource governor → validated providers
                    ↓
One engine-owned writer
                    ↓
SQLite: scan runs, roots, occurrences, content, artifacts,
        vectors, jobs, runs, selections, clusters, proposals,
        operations, cases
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

The referenced-root release candidate deliberately stops short of a managed-vault `asset → resources → objects → source occurrences` graph. That is a later product extension, not a missing invariant in this headless release.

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

Schema v14 makes completed evidence append-only in both code and SQLite triggers. An identical retry reuses identity; changed output, input, release, or configuration creates another generation. Immutable content evidence is keyed by SHA-256 and can be materialized for several file occurrences, while paths, corrections, selections, and organization decisions remain occurrence-scoped. Workflow and provider releases resolve before job creation, and every item stays pinned even if the current provider later changes.

Every job-owned artifact also records a direct immutable `source:file` provenance edge in the same completion transaction. The edge names the catalogued occurrence and exact input SHA-256, so an inspector need not infer source identity from an artifact lookup field or provider payload. This remains evidence provenance; it does not authorize a filesystem mutation.

Schema v15 adds structured per-item evaluation measurements. Schema v16 adds
immutable bounded document-segment vectors: a parent evidence artifact remains
file-bound and records source/file plus upstream-artifact provenance, while each
segment row holds only its ordinal, source kind, character range, text SHA-256,
token count, and vector. Segment text remains in the source extraction/OCR
artifact. Exact duplicate content rematerializes the same segment vectors with
new occurrence provenance. BGE Small and EmbeddingGemma are offline
persistent-worker reference contracts; their tokenizer/task prompt,
truncation, pooling, normalization, dtype, dimensions, model revision, and
artifact hash are explicit and immutable.

Schema v17 adds bounded cluster runs as derived ledger evidence. A run pins one
immutable selection snapshot plus the exact current relationship and
provider/model-release inputs it consulted. Groups are local to that run;
neither a group ID nor an agent label asserts a stable filesystem category.
Completed runs, groups, memberships, validation measurements, interpretations,
and revisions are append-only. Group records retain compact representative and
boundary file handles, confidence/signal summaries, and validation—not source
text, image bytes, or an all-pairs similarity matrix. Owner-confirmed
interpretations supersede agent suggestions by reference without deleting them.

The initial engine provides deterministic SHA-256 and verified perceptual
relationship components, blockwise bounded cosine-neighbor communities,
density-style noise handling, explicit fixed-count vector grouping, and
versioned late fusion of relationship, vector, filename-token, and temporal
signals. Vector inputs are current, pinned to one compatible release, and fail
closed on dimension or byte-budget mismatch. Current `embedding.text.segment`
evidence is aggregated only in memory as a deterministic l2-normalized mean
centroid per file; the run pins its parent artifact and segment locators/hashes,
counts every segment byte, and never persists a duplicate file vector or text.
`cluster-compare` computes bounded non-persisted cross-candidate partition
stability, including singleton noise, so immutable run validations remain
unchanged. A derived revision can merge,
split, exclude, or relabel groups; a reweight must name a compatible rerun
specification rather than editing a completed membership. Cluster-backed file
selections are ordinary immutable selections and do not bypass shadow planning,
proposal, preflight, approval, or the transaction journal.

Schema v18 adds the durable Case v1 envelope. A case persists the owner
objective, operating mode, bounded constraints, status, append-only events,
proposed roots with a pre-registration preview, and typed links to existing
roots, pipeline runs, jobs, selections, cluster runs, proposals, and
transactions. It references these objects without duplicating them and without
approving proposals, minting capabilities, or authorizing filesystem mutation.
Links and events are trigger-enforced append-only; only case status and the
single proposed→admitted root transition are mutable, each recorded as an
event. The pre-registration root preview is a bounded observation (counts,
bytes, extension facets, depth/fan-out, inaccessible or placeholder material,
likely packages and sidecars) that registers, indexes, hydrates, and mutates
nothing; it is not catalog truth until a root is admitted and reconciled by
the normal scanner. A RunSpec may declare a `case_id`; the run is then
attached as a link, and a case `stop_before`/`max_roots` constraint refuses a
broader RunSpec before any run is created. Cases are not a general DAG or a
second scheduler: they record what happened through existing typed commands.

## Resumable execution and providers

Coverage needs become durable `job_items`; each processing attempt records its provider, worker, tier, request, result or error, and time. A worker claims one item with an expiring lease. Completed items are never repeated when the job resumes, while an expired lease can be explicitly returned to the queue.

Providers advertise capabilities and use bounded adapters:

- `builtin-text` for the bundled deterministic extractors.
- `command-json` for a trusted local executable receiving one JSON request on standard input and returning one evidence result.
- `external-agent` for bounded work exported to Codex, Claude, a VLM, or another reviewer and later imported as JSONL.
- `persistent-jsonl` for a supervised local process that loads once, announces readiness and memory, accepts bounded batch frames, emits heartbeats and per-item results, and unloads at the run boundary.

The SigLIP2 visual candidate is one such worker: it runs cache-only, returns
separately normalized image and text-query vectors in the same pinned space,
and binds its ready frame to the model revision, dimensions, processor
preprocessing, pooling, and runtime contract. It remains a candidate until a
recorded local quality gate selects it; worker safety alone is not selection.
- `cloud-json` for an explicitly armed, direct text-only semantic-evidence
  candidate. The engine compiles a capped set of current source segments,
  validates the pinned prompt hash and taxonomy before transport, and accepts
  only schema-validated, source-cited JSON. It sends no paths, filenames,
  images, tools, or raw filesystem requests; it retains normalized evidence,
  request/response hashes, usage, and latency but never a raw vendor response.

Versioned escalation policies choose eligible providers by evidence kind and advance on ambiguity, low confidence, or exhausted retries. Eligibility does not itself grant concurrency. A resource governor admits work according to resource class, budget profile, item/byte/memory/complexity ceilings, measured peak usage, and host pressure.

Providers never write SQLite. They accept schema-validated JSON and return a schema-validated result envelope. The engine performs I/O and inference outside database transactions, then atomically commits the artifact, vector, provenance, attempt, measurements, and terminal job-item state through one writer path. Cheap catalog rows use bounded microbatches; expensive provider results checkpoint per item or small batch.

Persistent supervised local-model workers keep one pinned release loaded across a bounded job run and process framed JSONL. The implemented supervisor validates a ready frame, caps item and byte counts, accepts heartbeats, times out idle workers, restarts a dead worker on subsequent work, and unloads at the run boundary. The checked-in stub proves the protocol without downloading weights. Python, Swift/Vision/Core ML, direct cloud JSON, and explicitly imported agent-review evidence share the same provider-result contract; only the engine owns canonical state.

## Resource and complexity bounds

Resource classes separate catalog enumeration, disk streaming, image decode, local model, native ANE/Core ML, external review, and database writes. Interactive, balanced, and overnight profiles vary item/byte/declared-peak ceilings without removing hard limits. The current synchronous executor retains at most one expensive item outside SQLite; persistent workers additionally enforce declared batch-item and batch-byte limits. New work pauses without losing completed evidence under unsafe available-memory, thermal, or low-power state, while impossible byte/peak declarations fail explicitly.

Potentially superlinear work declares its estimate before execution. Perceptual-hash matching builds a transient deterministic pigeonhole-band candidate map from the stricter required 64-bit pHash/dHash distance, then applies exact Hamming checks to both hashes before recording an inferred relationship. The generated pair cache refuses above the caller's explicit comparison budget and reports both possible and generated counts; it is not a persisted index or an alternate authority. File and segment vector search stream through an O(k)-memory top-k heap and report candidate count, dimensions, bytes read, and latency. Segment retrieval collapses the best bounded segment back to its file and exposes a locator, never a copied text payload. Segmentation uses the pinned tokenizer, refuses truncation, and caps 64 segments per file/1,000 per job. Image pixels, PDF pages, extracted bytes, DOCX XML expansion, provider frames, summary rows, and summary bytes have explicit ceilings.

Cluster configurations separately cap item count, vector bytes, selected
neighbors, comparisons, runtime, and comparison candidates before expensive
work begins. Cosine construction scans fixed blocks and retains only bounded
per-file neighbors; fusion combines normalized edge scores late rather than
creating a new canonical embedding. A budget or runtime refusal occurs before
a completed cluster record is committed. Validation records coverage/noise,
size distribution, cohesion/separation diagnostics, duplicate consistency,
ambiguity, exemplar consistency, and evidence availability with explicit
applicability. It is not a substitute for a grounded owner or agent judgment.

## Typed intent compiler

Agents translate niche natural-language requests into versioned data contracts; they do not assemble filesystem calls. `QuerySpec` evaluates explicit include/exclude predicates over paths, metadata, current evidence, corrections, and relationships. The resulting immutable selection is reused when both the normalized spec and filesystem snapshot are unchanged. A changed result creates a new selection and an inspectable added/removed diff.

`OrganizationSpec` applies ordered destination rules to one selection with explicit ambiguity and unmatched policies. The compiler preserves the selection snapshot's expected file identity and produces the same plan hash for unchanged input. Saved rules bind both specs; shadow runs persist projected action diffs but never create a proposal or mutate files.

## Typed run orchestration

A small versioned `RunSpec` lets an agent request baseline indexing and several registered workflows across bounded roots with one resource profile, hard limits, and failure policy. The implemented compiler records a durable parent run and stable child baseline-run/job handles, resumes those handles, and never crosses the declared stop-before boundary. A RunSpec may attach to one open case through `case_id`; the resulting parent run is appended to that case as a typed link and a case constraint can refuse a broader RunSpec. Evaluation, query, and organization compilation remain explicit typed commands until acceptance evidence justifies adding them to the compiler. Multi-root parent runs are read-only; organization proposals remain single-root and always stop before approval.

PFI does not implement a general DAG language. Supported composition stays typed and bounded; an agent expresses a novel plan by selecting supported stages rather than injecting loops or code.

## Mutation capabilities and recovery

Mutation has four separate gates: an immutable selection, an exact plan, live preflight, and a persisted capability. The capability is single-use and binds proposal, plan hash, actor, effects (`move`, `copy`, `quarantine`, `trash`), root, maximum items/bytes, and expiration. Execution atomically consumes it while acquiring a root mutation lock and journaling every intended operation before the first filesystem call.

Moves stay inside the registered root. Compound-file units (RAW+JPEG, Live Photos, `.xmp`/`.srt` sidecars) are co-moved together by `CompoundFileExpander`; orphaned companions are rejected at preflight. Internal mutations inside macOS packages (`.app`, `.photoslibrary`, `.bundle`) are strictly prohibited with `InvalidPackageOperationError`. Copies leverage APFS zero-byte Copy-on-Write (`clonefile`) on Apple filesystems with graceful fallback to `shutil.copy2` and 2GB free-space preflight headroom. Deletions are securely routed to the native macOS Trash (`~/.Trash`) rather than destructive `rm -rf`, with the catalog marked `trashed` and purged from FTS. Quarantine uses an engine-controlled private state directory; cross-volume quarantine copies are verified before the source is removed. Undo rechecks destination metadata and SHA-256 before restoring a move/quarantine/trash or removing only the copy created by that transaction. Partial state retains a root lock and exposes filesystem facts through `transaction-recovery`.

## Agent tools and progressive disclosure

The CLI follows the useful parts of Rote's tool contract:

- compact JSON and Markdown tables
- stable handles
- row/byte-bounded summaries with cursors and explicit truncation
- deterministic aggregates, facets, and representative samples before item-level drill-down
- hierarchical directory rollups via `directories` (Schema v23) and progressive semantic zoom (`pfi tree`)
- agent query micro-DSL (`pfi query "ext:pdf size:>1M"`) with token-conserving compact table formatting
- read-heavy inspection
- `NeedMoreContext` represented operationally as missing evidence or an ambiguous selection
- model-generated proposals rather than model-executed mutations
- exact plan-hash approval

## Persistent operational memory and context economy

The catalog, directory rollups, and evidence ledger—not a chat transcript—are the system's long-lived memory. A later session first performs cheap selected-root reconciliation (with two-tier probe hashing for files >128KB and `.pfiignore` subtree pruning), then reuses unchanged SHA-256 identities and current version-pinned artifacts. It schedules only new, changed, stale, missing, failed, or explicitly audited evidence. Expensive model work never reruns merely because a conversation ended.

Agents inspect this state through bounded summary, facet, coverage, relationship, selection, and cursor APIs. These return counts, representative samples, stable handles, truncation signals, and cost/coverage measurements before exposing item rows or raw content. A request such as “organize photos from this date range” therefore begins with ledger predicates and existing deterministic/semantic evidence; targeted file reads, visual inspection, or new enrichment are escalation steps, not the default. This reduces tokens and latency without hiding uncertainty or preventing exact drill-down.

Cluster inspection follows the same rule: `cluster-summary` returns validation,
group counts, labels, exemplars, boundaries, and cursors before `cluster-show`
returns member rows. Ambiguous or noise members can become a bounded immutable
selection for the existing external-agent enrichment path. Cluster comparison
only accepts compatible selection/release bindings and its recommendation is a
transparent diagnostic, never an automatic semantic or organization decision.
Case inspection follows it too: `case-summary` and `case-resume` return the
objective, status, link counts, admitted roots, and recent events before any
drill-down, so a fresh session resumes the user's work from one case handle.

PFI intentionally avoids an open-ended agent DSL. `RunSpec`, `QuerySpec`, and `OrganizationSpec` are the bounded typed composition layer, with `parse_query_dsl` compiling concise user/agent shorthand into validated QuerySpec objects. New summaries or predicates should be added when repeated real workflows need them; arbitrary loops, provider code, and unbounded result materialization do not enter the execution contract.

## Safety

Search, hashing, extraction, embeddings, and classification are non-mutating. Organization is limited to same-root moves, APFS copies, native macOS trash, and quarantine. It refuses overwrite, journals intent before mutation, revalidates file identity, guards compound companions and package boundaries, and supports undo only when the destination remains unchanged.

## Release-candidate boundary

Implemented and acceptance-tested: referenced-root indexing with nested-root protection, two-tier probe hashing, `.pfiignore` pruning, first-class directory tree rollups (`directories` schema v23), deterministic media evidence, strict provider contracts, atomic immutable evidence, content reuse, resource admission, persistent-worker supervision, typed search/selection/proposal compilation with query micro-DSL, schema-v17 bounded immutable cluster/interpretation records, compound-file co-movement, capability-bound mutation with APFS zero-byte cloning and native macOS trash recycling, recovery, byte-for-byte undo, and schema-v22 durable case envelopes. The full 9-step real-world owner pilot lifecycle is verified in `scripts/run_owner_pilot.py` and `tests/test_owner_pilot_acceptance.py`.

Deliberately outside this release: private-corpus calibration, Core ML adoption as an ordinary provider (the qualified challenger remains unselected), direct cloud-provider execution, whole-Mac unattended indexing, MCP, SwiftUI, managed-vault storage, approximate vector indexes, and distributed services. The generic provider and evaluation contracts accept later text, SigLIP2, sensitive-media, and owner-directed agent review without changing ledger ownership or mutation safety.
