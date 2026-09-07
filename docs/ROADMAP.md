# Product and Engineering Roadmap

**Updated:** September 7, 2026

PFI turns repeated agent perception into durable, versioned local evidence. Every phase must improve usefulness without sacrificing responsiveness, reproducibility, privacy, resumability, or the existing mutation boundary.

## Approved execution program

The owner approved the gated M9–M12 stretch on August 31, 2026. This roadmap is the durable program sequence; [`current/PLAN.md`](current/PLAN.md) remains the only detailed checklist for the phase currently being executed. Later phases open only after the preceding decision gate is recorded, so this approval does not bypass private-data, resource, model-download, cloud-cost, or filesystem-mutation boundaries.

1. **Finish M9 Phase 2 Gate 0.** Freeze one approved private corpus outside Git, run the prepare-only check, compare the two pinned offline providers sequentially, prove unchanged-input reuse, and record an `expand`, `hold`, or `stop` decision. Expand only to the already bounded Gate-1 limits when Gate 0 is useful and the host remains responsive.
2. **Run M9 Phase 3 and prepare M10 in parallel worktrees after a Phase-2 winner exists.** The native-runtime lane may convert only the selected text model and must compare preprocessing/output parity, cold and warm performance, memory, swap, and compute-unit configurations against the reference provider. The document lane may independently build fixtures, extraction/OCR provenance, bounded summaries, and acceptance tests without changing the selected embedding contract.
3. **Complete one real M10 document workflow.** Exercise native extraction first, then bounded local OCR only for scan/image material or scanned PDFs, selected chunk embeddings, summary-first search, immutable selection, reviewed organization proposal, execution, and undo on a bounded owner-selected archive. Optimize only measured bottlenecks.
4. **Open M11 as independent gated lanes.** Scale pHash candidate generation while retaining exact Hamming verification; qualify visual retrieval on a small frozen corpus; add page identity and bounded page-level vision after M10; and evaluate sensitive-media agreement with independent local evidence and explicit abstention. Video remains a feasibility lane after image/page work proves useful.
5. **Make the M12 surface decision from usage evidence.** This is complete:
   choose a read-only MCP adapter as the first client sequence because
   agent-operated CLI/skill workflows are proven and owner visual-review work
   is not. Its later gate is strictly inspection-only; a sandbox/bookmark
   spike cannot become a second source of truth or write SQLite directly.

The stretch is expected to produce defensible runtime and product decisions, reusable document workflows, selected M11 foundations, and one evidence-based M12 surface direction. It does not promise a polished commercial application, production-sensitive classifier, bulk-video system, or unattended whole-Mac daemon in the same pass.

### Execution and integration policy

- The primary task owns phase sequencing, private-root operations, integration, canonical documentation, and release gates.
- Subagents receive bounded audits or isolated worktree scopes; they do not independently inspect private corpora or merge competing architecture changes.
- Parallel implementation is permitted only when file ownership and contracts are separated. M9 Phase 3 owns selected-runtime conversion and parity; early M10 owns document fixtures, Vision/OCR provenance, summaries, and workflow acceptance.
- Every branch ends with focused commits, tests proportionate to its risk, a clean worktree, and an updated current cursor. Findings that do not change an invariant belong in status or evaluation reports, not new ADRs.
- SQLite remains authority even when rebuildable pHash/vector indexes or client surfaces are added. Providers and clients never write it directly.
- One substantial local model is resident by default. Work remains bounded by items, bytes, decoded pixels, declared peak memory, observed pressure, time, and complexity; completed items commit continuously in short atomic transactions.

## Completed — Headless release candidate

Schema v14 provides resumable selected-root indexing, incremental identity, deterministic media evidence, immutable provider artifacts, content reuse, bounded resource admission, persistent-worker supervision, typed intent, bounded summaries, and reviewed recoverable organization. The completion record is [`current/ACCEPTANCE.md`](current/ACCEPTANCE.md).

## M9 — Text retrieval qualification

### Phase 1: repository-safe reference lane — complete

- Qualify cached BGE Small EN v1.5 and EmbeddingGemma 300M through the canonical ledger and persistent-worker contracts.
- Pin preprocessing and output semantics before comparing runtimes or converting formats.
- Measure ranked-retrieval quality, latency, throughput, vector storage, peak memory, failures, restart/resume, and unchanged-work reuse.
- Use one model resident at a time under interactive and balanced profiles on the 16 GB host.
- Select only a provisional reference from repository fixtures; preserve uncertainty.

Gate passed: both cached models completed through the canonical ledger, the reproducible offline report records resource/evidence measurements and reuse, all validation gates passed, and no private corpus entered Git. BGE Small is the provisional low-memory reference; EmbeddingGemma remains the quality challenger.

### Phase 2: private-corpus qualification — complete

- Import an explicitly designated bounded corpus through the path-free manifest workflow.
- Add owner-reviewed queries and graded relevance without committing content, paths, embeddings, or judgments.
- Repeat quality/resource measurements and test summary-first agent retrieval on realistic archives.

Gate: the reference model is useful on owner data, remains responsive, and shows measured reuse across repeated sessions.

This phase starts with a small explicitly selected root and hard item/byte limits. It must measure incremental reconciliation, missing/stale evidence only, bounded agent summaries, and host responsiveness before corpus size increases.

Gate passed on the bounded private corpus: both offline releases achieved complete coverage and unchanged-input reuse with no swap or failures. BGE Small won the predeclared decision rule on quality, throughput, memory, and storage. Expansion is held because both whole-document lanes truncated every long input; M10 chunk/page retrieval is the higher-value next quality test. The aggregate-only record is [`evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md`](evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md).

### Phase 3: native deployment comparison — complete, retain Python/MPS

- Export only the qualified reference to Core ML.
- Compare reference vectors, tokenizer behavior, truncation, pooling, normalization, latency, throughput, memory, and compute-unit behavior against the established lane.
- Retain MLX or Python/MPS when Core ML does not provide sufficient parity or operational benefit.

Gate: a recorded runtime decision based on the same corpus and contracts, not platform preference.

Public tokenizer/vector and resource gates passed for the external Core ML challenger, including a favorable requested `.cpuOnly` public-fixture result. The owner-only retrieval confirmation stopped on incomplete/stale baseline input before native enrichment, so the selected Python/MPS provider remains in service. See [`evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md`](evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md); a complete unchanged private baseline is required before reopening this decision.

## M10 — Document workflows

- Combine baseline indexing, native extraction, bounded Apple Vision image/scanned-PDF OCR, and the selected text provider.
- Pilot bounded document roots using summary-first queries, immutable selections, proposals, and undo.
- Improve only measured bottlenecks: batched coverage SQL, extraction formats, privacy-preserving review, or vector indexing.

Gate: repeated real workflows save time while staying within memory/thermal budgets and requiring no conversational reconstruction of prior evidence.

Repository-safe foundation complete: a public disposable mixed-document fixture now proves native extraction, local OCR contract persistence, immutable `source:file` provenance, bounded summaries, evidence-scoped selection, typed proposal, preflight, one-use approval, journaled move, and undo. Schema v16 also adds source-bound, tokenizer-capped BGE text chunks, exact-content reuse, and bounded file-collapsed segment retrieval. The local Vision adapter now renders scanned PDFs one bounded page at a time and returns page-to-character locators, but this is a route and evaluation seam rather than an OCR-quality selection. The next gate is one owner-selected copy of 20–50 mixed documents; Vision accuracy, page-level visual retrieval, and a real archive report remain unqualified.

Before any owner copy, a separate public-first semantic-evidence lane may compare
explicitly armed cloud JSON candidates on bounded local BGE source chunks. It
keeps local chunk vectors as retrieval authority, sends no paths or images,
retains no raw responses, and records aggregate quality/cost/latency evidence
under a small explicit budget. It changes neither the OCR policy nor
organization authority.

## M11 — Visual and sensitive intelligence

- Qualify a pinned local CLIP/SigLIP-style image/text embedding lane as a
  required retrieval and clustering capability after the document lane is
  stable; do not make it conditional on pHash or metadata failing a small
  fixture.
- Add bounded visual search, document-page retrieval, and calibrated sensitive-media agreement.
- Add pHash candidate indexing or an approximate vector index only after measured corpus thresholds justify it; SQLite remains authority.

Gate: owner-reviewed quality, explicit abstention, bounded decode/inference, and no cloud dependency for sensitive decisions.

The repository-safe pHash/dHash candidate-generation foundation is complete: it uses a transient deterministic pigeonhole-band map from the stricter required threshold, preserves exact dual-Hamming verification and inferred/unreviewed relationship state, and refuses above an explicit candidate-pair budget. Visual retrieval, sensitive-media calibration, page-level work, video, and a persistent index remain closed.

### Agent-guided clustering and interpretation — active foundation

Schema v17 adds a separate bounded derived-analysis lane over existing
selections, relationships, and pinned vector evidence. It can compare a small
compatible broad/balanced/fine configuration set, inspect bounded
representatives and ambiguity, append attributable agent/owner
interpretations, preserve derived merge/split/exclude/relabel history, and
compile a selected group back into the ordinary immutable-selection path.
It adds no cloud execution, model download, client, or mutation authority.

The next gate first hardens the workflow findings from disposable normal-user
and adversarial agent role-play, then converts the current per-item SigLIP2
scaffold into a bounded persistent local worker and qualifies both image
embeddings and text-to-image queries. A richer disposable mixed document/image
fixture and one owner-selected backed-up pilot follow only after explicit
intent, granularity, signal, and ambiguity choices. Any cluster-backed
organization work remains shadow-only until separately reviewed through the
normal proposal workflow.

Before further model comparison or the owner pilot, add the cross-cutting
workflow spine and executor described in
[`current/CASE_AND_STREAMING_EXECUTION.md`](current/CASE_AND_STREAMING_EXECUTION.md):
a thin durable case with bounded root preview, then dependency-driven streaming
admission and temporary provider batches over durable per-file job items.
Durable inspection/review, proposal-enforced compound-file co-movement, and
outcome/dependency-impact receipts must precede real organization work.

## M12 — Product surface decision complete; implementation deferred

- Selected first sequence: a read-only MCP adapter over existing bounded CLI
  inspection operations. The rationale and implementation gate are in
  [`evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`](evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md).
- Keep the CLI/engine, SQLite authority, capability approval, journal,
  recovery, and undo as the sole authority boundaries. The adapter must neither
  access SQLite directly nor expose any write, approval, apply, or undo path.
- Defer a native/menu-bar/SwiftUI review client until owner measurements show
  repeated visual decisions are the limiting workflow. Managed-vault mode and
  commercial packaging remain contingent on demonstrated workflows.

Later implementation gate: every exposed tool maps to an existing read-only
CLI-equivalent result with bounded/cursor-safe output and tests; zero ledger or
filesystem mutation occurs; no second source of truth or business logic is
introduced.

## Cross-phase engineering gates

- One canonical ledger and no provider-owned manifests or vector databases.
- The durable catalog, content identities, and versioned evidence are the system's persistent operational memory; conversations are never required to reconstruct prior work.
- A thin case handle connects one user objective to its roots, technical
  objects, inspections, decisions, and outcome without becoming a second
  authority or general workflow engine.
- Cheap reconciliation first; hash and enrich only new, changed, stale, missing, or audit-sampled content.
- Enrichment may begin from committed discovery microbatches; durable per-file
  items execute in temporary compatible batches, and only complete traversal
  may finalize disappearance reconciliation.
- One substantial local model resident by default; independence never implies concurrent admission.
- Bounded item/byte queues, short atomic commits, backpressure, resumability, and continuous measurement.
- Summary/facet/cursor inspection before raw item or content expansion to conserve agent context and tokens.
- Agent tools return stable handles and bounded aggregate views; raw content and visual inspection are explicit, targeted escalation steps.
- Model selection considers quality, memory, throughput, latency, storage, thermal behavior, privacy, license, and failure recovery.
- No general DAG, custom vector service, whole-Mac unattended indexing, permanent purge, or UI-first rewrite.
