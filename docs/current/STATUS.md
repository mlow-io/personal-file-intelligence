# M9 Text-Embedding Qualification Status

**Updated:** August 31, 2026

**Branch:** `m9-private-corpus-qualification`

**Foundation:** `main` at `35f7bc5eecca2f6e7b1daea2a3278d2fdc26215f`

**Current cursor:** M9 Phase 2 Gate 0 — private corpus frozen and prepared; sequential offline model qualification is next

## Authority map

- [`NORTH_STAR.md`](NORTH_STAR.md): purpose and invariants
- [`../ARCHITECTURE.md`](../ARCHITECTURE.md): implemented schema-v15 architecture and canonical PDF source
- [`../archive/M8_EXECUTION_HARDENING.md`](../archive/M8_EXECUTION_HARDENING.md): retired design RFC retained only for history
- [`PLAN.md`](PLAN.md): only active checklist and acceptance criteria
- [`STATUS.md`](STATUS.md): current cursor, validation, risks, and remaining external work
- [`ACCEPTANCE.md`](ACCEPTANCE.md): requirement-to-evidence release-gate record
- [`DECISIONS.md`](DECISIONS.md): consequential architecture decisions only
- [`../ROADMAP.md`](../ROADMAP.md): M9–M12 product and engineering sequence
- [`../../CHANGELOG.md`](../../CHANGELOG.md): user-visible milestone history

The former phase declaration and separate M8 checklist were merged into this authority set. Git history preserves their detail.

## Operating boundary

PFI remains headless and directly operated by Codex or Claude through repository skills and `bin/pfi`. SQLite is canonical state. Providers produce evidence; they do not mutate files or own the ledger. Organization still requires immutable selection, exact proposal, live preflight, expiring capability, journaled execution, and unchanged-state undo.

The owner approved the exact bounded Gate-0 root on August 31, 2026 and approved execution of the gated M9–M12 program recorded in [`../ROADMAP.md`](../ROADMAP.md). A mode-restricted private manifest, ledger, and prepare report now hold 12 distinct text-rich candidates, eight pre-results queries covering every required family, graded relevance, the immutable candidate snapshot, and a clean completed baseline. No private paths, query text, judgments, hashes, or ledger content entered Git. Approval of the program does not waive later resource, download, cloud, or mutation gates. Core ML conversion, visual intelligence, MCP, SwiftUI, managed-vault storage, whole-Mac unattended indexing, additional model downloads, and paid cloud calls remain deferred until their roadmap gates open.

## Working foundation

- Schema v15 ledger with forward migrations, diagnostics, verified backup, streaming portable export, and structured evaluation measurements
- Selected-root scan, streamed SHA-256, text extraction, FTS5, and exact duplicates
- Versioned artifacts, corrections, taxonomies, provenance, and typed relationships
- Durable jobs, item attempts, leases, escalation policies, and external-agent import
- Typed query and organization compilers with immutable selections and shadow rules
- Capability-bound move/copy/quarantine, root locks, journal, recovery inspection, and undo
- Evaluation sets, pinned model releases, metrics, reports, and isolated predictions
- EXIF-normalized thumbnails, deterministic dHash/pHash, inferred visual relationships, and native Vision OCR
- Optional pinned Nomic, SigLIP2, sensitive-media, Gemini embedding, and Gemini VLM provider scaffolds
- Four repository-backed Codex/Claude skills sharing the CLI and ledger
- Offline persistent BGE Small and EmbeddingGemma text providers with immutable preprocessing/output contracts
- Root-relative hash-pinned retrieval-manifest import and release-specific canonical vector evaluation
- Gate-0 importer limits, immutable candidate selections, exact candidate-hash/provider-release vector ranking, and interruption-safe worker cleanup
- A redaction-safe private qualification runner enforcing 12 candidates, eight query-family-covered queries, 50 MiB candidate bytes, exact-content dedupe, source-SHA binding, sequential local models, fresh-process reuse, and owner-only private report/state paths

## Milestone validation

| Milestone | Evidence |
|---|---|
| v0.1 baseline | Disposable scan → hash → extract → search → selection → proposal → move → undo passed; baseline commit `f111c06` |
| v0.2 foundation | Schema migrations, evidence graph, jobs, specs, capabilities, recovery, and complete disposable acceptance reached 17 tests; foundation commit `35f7bc5` |
| M8 evaluation | Schema v7/v8 evaluation and artifact-vector controls, multi-provider reports, and model-release identity reached 22 tests |
| Deterministic/native providers | Media fingerprints and near relationships passed fixtures; Swift Vision OCR compiled and recognized a generated invoice |
| Optional providers | Nomic/SigLIP2 and Gemini runners were registered without weight downloads or cloud calls; cached Falconsai ViT executed only as a runtime probe |
| Default ledger | Backed up, migrated to schema v8, bootstrapped with 11 providers/eight workflows/seven policies/seven releases, and passed integrity diagnostics |
| Architecture audit | M8 hardening design and PDF committed at `294d7b8`; 22 tests, source compilation, four skill validations, and representative PDF rendering passed |
| Documentation authority | One plan, one status, and one implemented architecture replace overlapping phase/checklist documents; the M8 RFC is retired to the archive. |
| RC1 safe-scan core | Schema v9 adds scan generations, leases, partial traversal safety, materialization policy, paged hashing, stable-read rejection, and audit rehashing; 30 tests include v8 migration and expired-worker recovery |
| RC1 composite index | Schema v10 adds durable pipeline runs, stages, and attempt history; `pfi index` and `pfi index --resume` cover catalog, hash, deterministic media, relationships, and summary with reuse and refusal tests; 35 tests pass |
| RC2 immutable evidence | Repository JSON Schemas and 18 shared fixtures guard Python/Swift/external contracts. Provider/workflow releases are pinned, completed evidence is trigger-enforced append-only, completion is atomic, and identical bytes reuse content evidence while paths remain distinct. |
| RC3 resource governance | Three profiles enforce byte/peak-memory ceilings and pause on host pressure. Image pixels, PDF pages, text/XML expansion, provider output, pHash comparisons, and vector memory are bounded; linear vector search is streaming top-k with measurements. |
| RC4 agent runtime | A supervised framed-JSONL stub proves one load across several items, heartbeats, bounded frames/batches, timeout/restart, and unload. `runspec-run` composes multi-root baseline/workflow work; `summary` returns cursor/byte-bounded job, selection, evidence, and duplicate views. |
| RC5 acceptance | 62 automated tests and `scripts/rc_demo.py` prove stress/incremental behavior plus baseline → enrichment → search → selection → reviewed capability → move → undo on disposable data. Both Swift providers build, 18 contract fixtures and four skills validate, and fresh/legacy-copy schema-v14 diagnostics are clean. |
| M9 Phase 1 | BGE Small and EmbeddingGemma completed fully offline through ordinary jobs and canonical vectors on a fresh schema-v15 ledger. Both scored 1.0 Recall@1/MRR on the deliberately simple fixture; BGE used 12,288 vector bytes and about 497 MiB peak worker RSS versus 24,576 bytes and about 900 MiB for Gemma. Durable resume, malformed-input refusal, zero-item unchanged reuse, bounded summaries, and clean diagnostics passed; 64 tests pass. |
| M9 Phase 2 preflight | Candidate snapshots cover every file, actual built-in extraction bytes must match the pinned source SHA, evaluation refuses missing/moved/changed input, ranking requires the exact pinned provider release/configuration, and manifest limits create an immutable enrichment selection. Private SQLite/report state is owner-only; exact duplicates and non-text candidates refuse before indexing; persistent workers close on all exits; resident-worker admission avoids double-charging model memory; a disposable two-document rehearsal completed both models plus fresh-process reuse; and 90 tests pass. No private corpus was processed before owner approval. |
| M9 Phase 2 Gate-0 prepare | The approved private root was frozen outside Git as 12 unique text-rich candidates and eight query-family-covered judgments. The resumable baseline completed, the immutable selection and candidate snapshot were imported, bounded summary handles and diagnostics were recorded privately, owner-only modes were verified, and no model ran. One bounded resume now handles an otherwise clean iCloud baseline whose first hash pass reports only transient stale reads. The full suite reaches 91 tests. |

## Completed M9 Phase 1

The repository-safe lane is complete. [`../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md) records exact revisions, configuration, commands, measurements, limitations, and the provisional decision. BGE Small is the low-memory reference; EmbeddingGemma remains the realistic-corpus challenger. Perfect fixture quality proves the harness, not model superiority.

The detailed sequence and acceptance criteria live only in [`PLAN.md`](PLAN.md).

## Known implementation risks

- Near-duplicate construction now refuses above an explicit comparison budget, but bounded candidate generation is not yet implemented.
- Coverage is bounded-memory for agent summaries but still performs per-file evidence lookups; batched SQL is a measured optimization target.
- The RunSpec compiler intentionally composes baseline and registered workflow jobs; evaluation/query/proposal stages remain explicit typed CLI operations rather than a general workflow engine.
- External review exports absolute paths; privacy-preserving contact sheets/redaction remain future work.
- Trusted `command-json` executables are a plugin boundary, not a sandbox.
- Rename continuity and hard-link modeling remain best effort.

## Model and external validation deliberately remaining

- Qualify BGE Small and EmbeddingGemma on a small explicitly selected private corpus through the path-free import flow; do not commit its paths, text, embeddings, or judgments.
- Convert only the later private-corpus winner to Core ML and compare it against the pinned reference output.
- Calibrate sensitive-media thresholds on an owner-labeled private corpus; Apple system analysis is disabled by current host policy.
- Invoke Gemini challengers only with explicit credentials, privacy policy, and cost approval.
- Convert measured winners to Core ML only when conversion improves the actual deployment path.
- Run broader personal-folder pilots only after the disposable release-candidate acceptance suite passes.

## Next action

Run the two pinned cached providers sequentially in a new owner-only private ledger: BGE Small under `interactive`, then EmbeddingGemma under `balanced`. Stop on resource pressure or candidate drift; otherwise verify release-specific vector coverage, metrics, per-family top-five review packets, and fresh-process zero-item reuse. Do not expand the corpus or convert to Core ML until the owner review and redacted `expand`, `hold`, or `stop` decision are recorded.
