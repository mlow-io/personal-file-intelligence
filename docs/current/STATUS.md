# Release-Candidate Status

**Updated:** August 27, 2026

**Branch:** `m8-headless-codex-pipeline-lab`

**Foundation:** `main` at `35f7bc5eecca2f6e7b1daea2a3278d2fdc26215f`

**Current cursor:** RC5 — Release-Candidate Acceptance

## Authority map

- [`NORTH_STAR.md`](NORTH_STAR.md): purpose and invariants
- [`M8_EXECUTION_HARDENING.md`](M8_EXECUTION_HARDENING.md): temporary implementation RFC
- [`PLAN.md`](PLAN.md): only active checklist and acceptance criteria
- [`STATUS.md`](STATUS.md): current cursor, validation, risks, and remaining external work
- [`DECISIONS.md`](DECISIONS.md): consequential architecture decisions only
- [`../ARCHITECTURE.md`](../ARCHITECTURE.md): implemented architecture, reconciled and rendered at release-candidate completion
- [`../../CHANGELOG.md`](../../CHANGELOG.md): user-visible milestone history

The former phase declaration and separate M8 checklist were merged into this authority set. Git history preserves their detail.

## Operating boundary

PFI remains headless and directly operated by Codex or Claude through repository skills and `bin/pfi`. SQLite is canonical state. Providers produce evidence; they do not mutate files or own the ledger. Organization still requires immutable selection, exact proposal, live preflight, expiring capability, journaled execution, and unchanged-state undo.

This branch deliberately defers MCP, SwiftUI, managed-vault storage, whole-Mac unattended indexing, large model downloads, and paid cloud calls.

## Working foundation

- Schema v14 ledger with forward migrations, diagnostics, verified backup, and streaming portable export
- Selected-root scan, streamed SHA-256, text extraction, FTS5, and exact duplicates
- Versioned artifacts, corrections, taxonomies, provenance, and typed relationships
- Durable jobs, item attempts, leases, escalation policies, and external-agent import
- Typed query and organization compilers with immutable selections and shadow rules
- Capability-bound move/copy/quarantine, root locks, journal, recovery inspection, and undo
- Evaluation sets, pinned model releases, metrics, reports, and isolated predictions
- EXIF-normalized thumbnails, deterministic dHash/pHash, inferred visual relationships, and native Vision OCR
- Optional pinned Nomic, SigLIP2, sensitive-media, Gemini embedding, and Gemini VLM provider scaffolds
- Four repository-backed Codex/Claude skills sharing the CLI and ledger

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
| Documentation authority | One active plan and concise status replace overlapping phase/checklist documents; implementation RFC remains temporary until final architecture reconciliation |
| RC1 safe-scan core | Schema v9 adds scan generations, leases, partial traversal safety, materialization policy, paged hashing, stable-read rejection, and audit rehashing; 30 tests include v8 migration and expired-worker recovery |
| RC1 composite index | Schema v10 adds durable pipeline runs, stages, and attempt history; `pfi index` and `pfi index --resume` cover catalog, hash, deterministic media, relationships, and summary with reuse and refusal tests; 35 tests pass |
| RC2 immutable evidence | Repository JSON Schemas and 18 shared fixtures guard Python/Swift/external contracts. Provider/workflow releases are pinned, completed evidence is trigger-enforced append-only, completion is atomic, and identical bytes reuse content evidence while paths remain distinct. |
| RC3 resource governance | Three profiles enforce byte/peak-memory ceilings and pause on host pressure. Image pixels, PDF pages, text/XML expansion, provider output, pHash comparisons, and vector memory are bounded; linear vector search is streaming top-k with measurements. |
| RC4 agent runtime | A supervised framed-JSONL stub proves one load across several items, heartbeats, bounded frames/batches, timeout/restart, and unload. `runspec-run` composes multi-root baseline/workflow work; `summary` returns cursor/byte-bounded job, selection, evidence, and duplicate views. 58 tests pass. |

## Release-candidate work remaining

1. Generated stress corpus and the complete disposable acceptance demonstration
2. Remaining worker-death/migration/pagination edge tests and CLI smoke validation
3. Repository skill refresh and exact Quickstart command verification
4. Final architecture reconciliation/PDF, status/changelog closeout, and clean release-candidate branch

The detailed sequence and acceptance criteria live only in [`PLAN.md`](PLAN.md).

## Known implementation risks

- Near-duplicate construction now refuses above an explicit comparison budget, but bounded candidate generation is not yet implemented.
- Coverage is bounded-memory for agent summaries but still performs per-file evidence lookups; batched SQL is a measured optimization target.
- The RunSpec compiler currently composes baseline and registered workflow jobs; evaluation/query/proposal stages remain explicit CLI operations until RC5 proves a minimal safe composition.
- External review exports absolute paths; privacy-preserving contact sheets/redaction remain future work.
- Trusted `command-json` executables are a plugin boundary, not a sandbox.
- Rename continuity and hard-link modeling remain best effort.

## Model and external validation deliberately remaining

- Download and benchmark Nomic and SigLIP2 only after the generic runtime is hardened.
- Calibrate sensitive-media thresholds on an owner-labeled private corpus; Apple system analysis is disabled by current host policy.
- Invoke Gemini challengers only with explicit credentials, privacy policy, and cost approval.
- Convert measured winners to Core ML only when conversion improves the actual deployment path.
- Run broader personal-folder pilots only after the disposable release-candidate acceptance suite passes.

## Next action

Build and run the RC5 disposable stress/acceptance demonstration, then reconcile the final architecture and render the release-candidate PDF.
