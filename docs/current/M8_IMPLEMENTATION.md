# M8 Pipeline Lab Implementation Ledger

**Status:** Active

**Operating mode:** Headless and directly Codex-operated

**Branch:** `m8-headless-codex-pipeline-lab`

This checklist is the implementation authority for M8. Update it when work lands, a candidate is rejected, or an external dependency prevents validation. Do not silently substitute a different model or product surface.

## Outcome

Codex can operate PFI from the terminal to determine missing evidence, run the cheapest sufficient deterministic/local/cloud/review tiers, compare provider performance, persist attributable results, and compile reviewed organization proposals. PFI continues to stop at the human capability boundary.

The immediate objective is not to declare one universally best model. It is to harden the execution substrate, then use the reproducible harness to select the right model and threshold for each pipeline. The canonical hardening design is [`M8_EXECUTION_HARDENING.md`](M8_EXECUTION_HARDENING.md).

## Architecture

```text
Codex / Claude
  └─ PFI skills and terminal commands
       └─ RunSpec compiler
            └─ Workflow + escalation engine
                 └─ resource governor
                      ├─ deterministic processors
                      ├─ local model providers
                      ├─ cloud model providers
                      └─ bounded agent/human review
                           ↓
                    versioned evidence ledger
                           ↓
          QuerySpec → OrganizationSpec → reviewed transaction
```

## 0. M8.1 execution and contract hardening

This is the current implementation gate. Do not broaden model downloads or begin a large corpus run until the first usable checkpoint below is complete.

### 0.1 Baseline indexing and reconciliation

- [ ] Add durable scan runs/generations with `complete`, `partial`, `failed`, and `cancelled` terminal states
- [ ] Replace whole-run `seen_ids`/large `NOT IN` disappearance handling with `last_seen_scan_id`
- [ ] Mark unseen occurrences missing only after a complete traversal
- [ ] Paginate hashing and checkpoint progress instead of materializing all candidates
- [ ] Revalidate file identity before and after hash/decode/extraction; discard stale results
- [ ] Add explicit iCloud/materialization state and `local_only`, `allow_download`, and `require_approval` hydration policies
- [ ] Compose catalog, hash, deterministic media, relationship, and report stages behind one baseline-index operation

### 0.2 Contracts, releases, and evidence scope

- [ ] Add canonical JSON Schemas and shared valid/invalid fixtures for every agent/provider process boundary
- [ ] Require provider resource, batching, timeout, checkpoint, and privacy declarations
- [ ] Validate provider output before any persistence and reserve standard output for framed results
- [ ] Make workflow releases immutable and bind a run to resolved workflow/provider/model/configuration identities
- [ ] Make completed evidence append-only; identical retries reuse identity and changed output creates a new generation
- [ ] Add content-scoped byte evidence while retaining occurrence-scoped path and organization context
- [ ] Consolidate legacy and artifact-bound vector paths; keep derived indexes rebuildable
- [ ] Ensure portable ledger export omits binary vector payloads

### 0.3 Persistence and recovery

- [ ] Route all canonical writes through the engine; providers never open the ledger
- [ ] Use bounded catalog write batches by item count and elapsed time
- [ ] Commit artifact, vector, provenance, attempt, measurements, and item completion in one short explicit transaction
- [ ] Add rollback tests for failure between every completion step
- [ ] Keep file I/O, model inference, network access, and agent review outside SQLite transactions
- [ ] Repair lease heartbeats and restart behavior for work that exceeds a default lease interval

### 0.4 Resource and complexity control

- [ ] Add resource classes for catalog, disk stream, image decode, local model, native ANE, cloud, and database writer
- [ ] Add `interactive`, `balanced`, and `overnight` budget profiles
- [ ] Bound queues by both item count and estimated bytes; prohibit unbounded task creation/result accumulation
- [ ] Measure observed peak memory and allow it to override provider estimates
- [ ] Pause new admission under memory pressure, thermal degradation, or low-power policy
- [ ] Replace file-count-only near-duplicate limits with `max_pairwise_comparisons` and bounded candidate generation
- [ ] Bound image pixels, document pages, extracted bytes, archive expansion, and provider result size
- [ ] Benchmark vector count/bytes/latency before adding a rebuildable ANN index

### 0.5 Agent surface and runtime

- [ ] Add summary/cursor modes for run status, coverage, facets, duplicate groups, failures, and representative samples
- [ ] Enforce output row and byte limits and disclose truncation/continuation cursors
- [ ] Add a supervised persistent JSONL local-model worker with one pinned release loaded at a time
- [ ] Add heartbeat, timeout, restart, unload, and per-item result semantics to the worker
- [ ] Add a minimal `RunSpec` that compiles roots, index profile, workflows, budgets, limits, and failure policy into existing durable IDs
- [ ] Keep each organization proposal single-root and stop every compiled run before approval

### 0.6 First usable checkpoint

- [ ] Sections 0.1–0.4 and bounded summary output have focused tests
- [ ] One disposable stress corpus proves bounded memory, partial-scan safety, resumption, and idempotent reuse
- [ ] Only then index one owner-selected bounded personal directory

## A. Evaluation substrate

- [x] Hash-pinned evaluation sets and immutable membership snapshots
- [x] Ground-truth annotations distinct from model artifacts
- [x] Provider/model release records with exact revision and configuration identity
- [x] Evaluation runs and per-item predictions/errors
- [x] Latency, memory, token, API-cost, bytes-uploaded, and privacy measurements
- [x] Classification precision, recall, specificity, F1, false-positive/negative rates, and calibration
- [x] Retrieval Recall@k, MRR, and nDCG
- [x] OCR character error rate and structured-field accuracy
- [x] Abstention and escalation accuracy when the corpus supplies escalation truth
- [x] JSON CLI output and durable Markdown evaluation reports
- [x] Model decision scorecard template covering selected/rejected candidates, dataset, hardware, costs, weaknesses, thresholds, and reevaluation date

## B. Pipeline order

### B1. Exact and near-duplicate media

- [x] SHA-256 baseline reuse
- [x] Normalized thumbnail provider with content-addressed local cache
- [x] 64-bit dHash and pHash evidence
- [x] Typed near-duplicate relationship materialization with explicit Hamming distances
- [ ] Optional visual-embedding challenger

### B2. Document understanding

- [x] Existing text extraction baseline
- [x] Apple Vision OCR/document-structure provider, with legacy text-recognition fallback
- [ ] Local text-embedding provider
- [ ] Document classification provider and taxonomy evaluation
- [ ] VLM escalation only for ambiguous layouts/fields

### B3. Image retrieval

- [x] Metadata and normalized-thumbnail baseline
- [ ] Local image/text embedding provider
- [ ] Query-to-image and image-to-image evaluation
- [ ] VLM descriptions only when retrieval or organization requires them

### B4. Sensitive-media review

- [ ] Private, hash-pinned evaluation set with owner-defined labels
- [x] Two independent local candidate families: Apple system Sensitive Content Analysis and Apache-2.0 ViT
- [ ] Calibrated safe/unsafe/ambiguous bands
- [x] Non-cloud agent/human fallback for material cloud services may refuse
- [ ] False-negative and privacy gates recorded in the policy

### B5. Complex PDFs and visual documents

- [ ] Native extraction/OCR first
- [ ] Page-level visual embedding challenger
- [ ] Cloud VLM only for unresolved charts, tables, layouts, or fields

### B6. Video

- [ ] Deferred until image pipelines are measured and stable
- [ ] Future sequence: container metadata → exact hash → keyframes → transcript → frame embeddings → bounded summary

## C. Initial candidate slate

Candidates remain unselected until evaluated.

| Purpose | First baseline | Challenger | State |
|---|---|---|---|
| Local OCR | Apple Vision `RecognizeDocumentsRequest`, with text-recognition fallback | Cloud VLM on failed pages | Planned |
| Local text embedding | `nomic-embed-text-v2-moe`, 256 and 768 dimensions | `gemini-embedding-001` | 768d lazy runner pinned; download/benchmark pending |
| Local image-text embedding | SigLIP2 Base | Larger SigLIP2/NaFlex | Base-224 lazy runner pinned; download/benchmark pending |
| Unified cloud embedding | Gemini Embedding 2 | Separate local text and visual models | Optional 768d provider scaffolded; credentialed benchmark pending |
| Routine cloud VLM | Gemini 3.7 Flash at low/medium reasoning | Current high-resolution Claude model | Optional low-thinking provider scaffolded; credentialed benchmark pending |
| Sensitive classification | Apple system analyzer + pinned Falconsai ViT | Human-reviewed ambiguity tier | Runners ready; owner corpus/calibration pending |

Jina Embeddings v4 is not the first local baseline because its approximately 4B-parameter footprint and Qwen Research License introduce performance and product-license complexity before demonstrated need.

## D. Provider implementation

- [x] Image normalization and thumbnail built-in provider
- [x] Perceptual-hash built-in provider
- [x] Swift Apple Vision OCR provider
- [x] Lazy local Nomic text-embedding provider
- [x] Lazy local SigLIP2 visual/text-embedding provider
- [x] Optional Gemini Embedding 2 provider with token/cost/upload accounting
- [x] Optional Gemini 3.7 Flash provider with low-thinking structured JSON and usage accounting
- [x] Provider lockfile with immutable Hugging Face revisions and release/configuration hashes
- [x] No API secrets in repository files or ledger payloads; credentials remain environment-only
- [ ] Convert only measured winners to Core ML

## E. Direct Codex workflow

```sh
bin/pfi scan ROOT --hash
bin/pfi evidence-coverage WORKFLOW --selection SELECTION
bin/pfi job-create WORKFLOW --selection SELECTION --policy POLICY
bin/pfi job-run JOB_ID --worker-id codex
bin/pfi eval-run EVAL_SET --release RELEASE
bin/pfi eval-report EVAL_RUN
bin/pfi vector-search "QUERY" --kind embedding.text --release RELEASE
```

- [x] Codex/Claude enrichment skill covers dependency-aware pipelines, evaluation, provider comparison, lazy downloads, and explicit cloud accounting
- [ ] A bounded real pilot runs without MCP or UI
- [ ] Proposal/capability/transaction boundaries remain unchanged

## F. Deferred surfaces

- [ ] MCP remains deferred until CLI/evaluation contracts survive real use
- [ ] SwiftUI and menu-bar product work remain deferred
- [ ] Managed-vault expansion remains deferred
- [ ] Background daemon remains deferred until synchronous-job friction is measured

## Validation and blocked-work log

Record unavailable downloads, missing credentials, framework incompatibilities, model-license concerns, and hardware limits here rather than hiding them.

| Date | Component | Result | Evidence / next action |
|---|---|---|---|
| 2026-08-25 | M8 phase | Started | Foundation preserved on `main`; headless branch and phase ADR committed. |
| 2026-08-25 | Evaluation substrate | Implemented | Schema v7, pinned releases/corpora, correction history, command/external evaluation, metrics, reports, and 19 passing tests. |
| 2026-08-25 | Deterministic media | Implemented | EXIF-aware 512px normalized PNGs, dHash/pHash artifacts, bounded pairwise similarity, inferred relationships, and 20 passing tests. |
| 2026-08-25 | Apple Vision OCR | Implemented and locally exercised | Swift 6.3 release build succeeded against macOS 26.5 SDK; `RecognizeDocumentsRequest` returned text, paragraphs, title, tables/lists arrays, and line-derived confidence from a generated document image. Legacy `VNRecognizeTextRequest` remains the pre-macOS-26 fallback. |
| 2026-08-25 | Local embedding candidates | Scaffolded, not downloaded | Nomic and SigLIP2 runners use MPS and exact Hugging Face commits; bootstrap registers releases without downloading weights. First real invocation requires the optional ML environment and network/cache access. |
| 2026-08-25 | Gemini cloud challengers | Scaffolded, not invoked | Official stable IDs verified as `gemini-embedding-2` and `gemini-3.7-flash`. Providers require environment-only `GEMINI_API_KEY`, explicit cloud policy, and report tokens, estimated API cost, and uploaded bytes. Stable service aliases cannot expose a public weight hash; the lock records model ID/config/date observed. |
| 2026-08-25 | Benchmark control plane | Implemented | `provider-benchmark` compares one immutable corpus across one or more releases/repeats without auto-selecting a winner; document/OCR/retrieval templates and model-decision template added; enrichment skill validated. |
| 2026-08-25 | Sensitive local consensus | Implemented; calibration pending | Apple system analyzer and pinned Falconsai ViT produce separate evidence; deterministic consensus accepts only two-way safe/unsafe agreement and escalates disagreement/unavailable Apple policy to non-cloud review. Apple analyzer compiled but reported `analysis_policy=disabled` on this Mac. The cached ViT ran on MPS against a synthetic landscape and returned safe with unsafe score `0.00432`; this proves execution only, not calibration. |
| 2026-08-25 | Default ledger | Ready | Verified backup created, full M8 registry bootstrapped (11 providers, eight workflows, seven policies, seven releases), schema v8 diagnostics clean. No roots/files are registered yet, so the first bounded pilot still requires an owner-selected directory. |
| 2026-08-27 | M8.1 architecture audit | Direction persisted; implementation pending | Resource, memory, batching, scan-generation, atomicity, immutability, contract, content-scope, complexity, summary, and `RunSpec` requirements were consolidated in `M8_EXECUTION_HARDENING.md`. Broad model benchmarking is now gated behind the first usable hardening checkpoint. |
