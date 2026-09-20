# Changelog

All notable implementation changes are recorded here. Architecture reasoning belongs in `docs/current/DECISIONS.md`; active progress belongs in `docs/current/STATUS.md`.

## Unreleased - Milestone M14 (Task-Oriented Agent Surface)

### Added
- Agent contract: `pfi context --case`, `pfi capabilities`, `pfi explain` over versioned `agent-{context,capabilities,explain,error}.v1.json` schemas; compact canonical JSON output with an exact `--max-bytes` ceiling (including the trailing newline), stable cursors, and `next_actions` computed from case state (`src/pfi/agentapi.py`).
- Stable error taxonomy (`PFIError`, 18 codes) with safe messages and recovery commands; coded stderr envelopes; `PFI_NOT_INITIALIZED` gate for agent commands.
- Task façade (`src/pfi/tasks.py`): `start`, `inspect`, `find --duplicates [--subtree]`, `enrich` (honest unsupported stub), `organize` (shadow-only; trash/move, preserve/flatten, in/out-of-root destinations), `review` (live preflight + exact plan hash), `apply --approved-plan HASH --actor`, `verify [--deep]`, `undo --approve`, `resume`; every artifact case-linked.
- Engine (additive): `destination_mode`/`structure_base` and `collision_policy: suffix` in OrganizationSpec compilation; absolute out-of-root move destinations with EXDEV verified-copy fallback; fixed double-compilation when a selection contains both members of a compound unit.
- Black-box harness (`scripts/pfi_blackbox_harness.py`, `scripts/run_agent_trial.py`): subprocess-only scripted actor discovering steps from `next_actions`, simulated owner restricted to actor-visible payloads, per-command telemetry, eight scenarios including cold resume; `token_usage` is recorded only from real runtimes.
- Canonical `skills/pfi` skill (operational protocol); `tests/test_skills_contract.py`.

### Changed
- Probe hashes are never treated as verified content identity: collision promotion is ledger-global, and duplicate groupers, exact-duplicate relationships, cluster exact edges, "SHA-256 pinned" gates, and content-scoped evidence exclude/reject `probe:%` values; `doctor` adds an advisory `probe_hashed_files` count.
- Selective invalidation flags files that newly satisfy a stored QuerySpec (`specs.file_matches_query_spec`; selection and saved-rule reasons; cluster runs inherit via pinned selections).
- The five `pfi-*-files` skills are deprecation redirects to `skills/pfi`; `scripts/install_skills.py`, README, and CLAUDE.md updated.
- `pfi context` `next_actions` are executable exactly as printed (`find` includes `--duplicates`; `plan_compiled` offers `review` then `apply`).

### Removed
- `scripts/simulate_agent_session.py` and `tests/test_agent_simulation.py`: the in-process, self-scored "100% compliance" simulation is superseded by the black-box harness and is no longer cited as agent validation.

### Tests
- 272/272 passing (`PYTHONPATH=src python3 -m pytest -q`): +5 probe integrity, +2 newly-eligible invalidation, +10 agent contract, +18 task façade, +3 skills contract, +11 black-box harness, −1 removed simulation.

## Unreleased - Milestone M12 & Track 13 (Real-World Owner Pilot & Surface Evolution)

- **Track 12A (Pilot Runner Enhancement & Adversarial Hardening)**:
  - Added `--target <path>` and `--shadow` CLI options to `scripts/run_owner_pilot.py` for live audits of real directories without mutation.
  - Expanded synthetic fixtures with adversarial edge cases (Unicode, emojis, trailing whitespace, complex duplicate patterns, zero-byte files, broken symlinks, deep nesting >15 levels) with execution time guaranteed <= 0.10s (passing in 0.051s).
- **Track 12B (Real-World Owner Pilot on Uncurated `~/Downloads`)**:
  - Registered and scanned `~/Downloads` with fast probe hashing and `.pfiignore` pruning.
  - Inspected directory hierarchy with `bin/pfi tree --depth 2` (47 files, 422 MB) without flat file dumping.
  - Isolated exact duplicate groups using micro-DSL `bin/pfi query "duplicate:yes" --format compact-table`.
  - Compiled and preflighted a shadow deduplication plan, minted a single-use capability token bound to the plan hash, recycled candidate duplicate to macOS Trash via native Foundation `trashItemAtURL`, and verified 100% byte-for-byte SHA-256 restoration via `transaction-undo`.
- **Track 12C (Agent Simulation & Actor-Critic Evaluation Harness)**:
  - Added `scripts/simulate_agent_session.py` implementing a multi-turn simulation between a skeptical owner persona and the PFI Assistant.
  - Evaluates 7 protocol invariants (token efficiency, shadow safety, zero raw `rm`, exact capability binding, native Trash routing, undo reversibility, and ledger integrity) with 100% compliance scoring and automated test `tests/test_agent_simulation.py`.
- **Track 13 (Read-Only Model Context Protocol Server Adapter)**:
  - Implemented lightweight, read-only MCP server `src/pfi/mcp_server.py` and executable wrapper `bin/pfi-mcp` per `M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`.
  - Exposes 4 read-only tools: `pfi_roots`, `pfi_tree`, `pfi_query`, and `pfi_summary`, with strict isolation from mutation and capability surfaces. Added 5 contract tests in `tests/test_mcp_server.py`.

## Unreleased - Tactical Remediation Track (RM-1 through RM-8)

- Completed the High-ROI Tactical Remediation Track (Milestones RM-1 to RM-8) resolving architectural friction, eliminating root overlap and duplicate indexing corruptions, expanding safety invariants for compound media and application bundles, unlocking native macOS trash and APFS zero-byte cloning, and verifying full-lifecycle owner pilot acceptance:
  - **RM-1 (Nested Root Elimination & Path Canonicalization)**: Enforced strict root isolation in `register_root` and `scan_root`. Nested child roots and enclosing parent roots are rejected with clear errors. Added `resolve_canonical_root` to identify the most specific enclosing root.
  - **RM-2 (Compound-File Co-Movement & Package Safety)**: Implemented automatic expansion of companion files (sidecars `.xmp`/`.srt`/`.vtt`, Live Photos `.heic`+`.mov`, RAW+JPEG pairs) with `co_movement_parent` linkage. Enforced macOS package boundary invariants (`.app`, `.photoslibrary`, etc.) refusing internal mutations with `InvalidPackageOperationError`. Added preflight detection for orphaned companions.
  - **RM-3 (Native macOS Trash Action & Reversible Undo)**: Added `trash` action to `VALID_ACTIONS` and bounded `--effect trash` capability. Integrates with native macOS trash (or safe custom trash directory), removes files from `search_fts`, and provides 100% byte-for-byte fidelity restoration and FTS re-indexing on `undo_transaction`.
  - **RM-4 (APFS Zero-Byte Cloning & Free Space Preflight)**: Implemented `apfs_clone` utilizing Darwin C `clonefile()` for instant zero-byte Copy-on-Write duplication with graceful fallback to `shutil.copy2`. Preflight enforces strict free space checking with 1.5x file size + 2GB safety buffer.
  - **RM-5 (First-Class Directory Hierarchy & Progressive Zoom)**: Schema v23 introduced `directories` table with parent/child links and rollups (`cached_file_count`, `cached_byte_size`). Implemented progressive semantic zoom CLI `bin/pfi tree` and Python API `directory_tree_summary`.
  - **RM-6 (Two-Tier Fast Hashing & Ignore Tree Pruning)**: Prunes ignored subtrees (`.git`, `node_modules`, `.venv`, `.pfiignore`, `.gitignore`) during traversal. Added two-tier probe hashing (`probe:<sha256(head+tail)>`) for files >128KB with automatic promotion and collision resolution to full SHA-256.
  - **RM-7 (Agent Query Micro-DSL & Compact Outputs)**: Implemented `parse_query_dsl` supporting `ext:`, `size:`, `path:`, `evidence:`, `duplicate:`, and lexical text, compiling to strict QuerySpec v1. Added `bin/pfi query` CLI with token-saving `--format compact-table`.
  - **RM-8 (End-to-End Owner Pilot Integration & Capstone Suite)**: Added comprehensive 9-step acceptance suite `tests/test_owner_pilot_acceptance.py` and standalone executable runner `scripts/run_owner_pilot.py` verifying full lifecycle on a 40+ file realistic mixed workspace with zero drift.

## Unreleased - M10 Owner Pilot Foundation, M11, and M12

- Replaced SigLIP2's one-shot visual adapter with an offline, bounded persistent
  JSONL worker that pins image/text preprocessing, 768-dimensional L2 output,
  capped batches, ready identity, and clean shutdown.
- Recorded the stopped generated-corpus M7 qualification: SigLIP2 met the local
  resource gate but missed the text-to-image retrieval gate, so it is not a
  default visual release and no challenger was fetched.

### Added

- Added read-only selective invalidation reporting for explicit changed file
  and artifact handles. It derives why only related selections, cluster runs,
  saved rules, and proposals are current or stale from immutable snapshots,
  declared evidence dependencies, and pinned vector inputs. The companion
  `impact-recompute` command refreshes exactly one requested derived target
  through the existing immutable paths; it never creates a workflow graph,
  walks dependents, or mutates a source. Disposable fixtures prove source
  identity and new-evidence paths, retained history, and narrow refreshes.
- Tightened selective recomputation to follow only an explicit selection
  refresh lineage, never an unrelated snapshot sharing the same QuerySpec.
  Impact reports now distinguish current from stale supplied evidence and
  direct stale evidence to the existing bounded workflow without scheduling a
- Added `scripts/m11_bge_qualification.py` to run a bounded, generated
  non-personal mixed-document semantic qualification using the cached offline
  BGE Small release (`bge-small-en-v1.5-segments`) through the normal PFI
  workflow. The runner executes a read-only Case, scans and extracts 6 documents,
  generates bounded segment vectors, compares broad (0.75), balanced (0.85), and
  fine (0.95) cluster configurations, isolates an ambiguous boundary document,
  records attributable label revisions and boundary enrichment review decisions,
  compiles shadow organization without proposal persistence, verifies clean
  diagnostics and zero source drift, and writes a completed case outcome receipt.
- Added a deterministic mixed-document Case/review acceptance fixture in
  `tests/test_case_review_e2e.py` covering an exact duplicate document pair, a
  topical pair with deterministic pinned text vectors, an ambiguous boundary
  document, and an unrelated outlier. The test verifies comparison of broad,
  balanced, and fine cluster configurations, deterministic boundary and noise
  isolation, agent-suggested and owner-confirmed labeling with an immutable
  revision preserving base history, a bounded boundary-only enrichment-request
  review item and attributable decision, cluster-backed useful group selection,
  shadow-only organization planning, zero proposals/approvals/transactions, and
  unchanged source files.
- Added a disposable end-to-end Case/review acceptance test covering root
  admission, scan/hash, immutable selection, exact clustering, durable
  inspection, typed review/decision, outcome receipt, bounded summaries, and
  unchanged-source/zero-mutation assertions.
- Completed one owner-delegated, review-only pilot against a bounded backup
  export in an ignored isolated ledger. Two hash scans covered 330 files with
  no observed drift; exact-content clustering found no duplicate edges and
  doctor was clean. The `partially-met` outcome and private receipt record no
  model/provider, proposal, approval, transaction, or source mutation.

- Added schema v21's case-scoped typed review inbox: immutable bounded review
  items, append-only attributable decisions, provider-neutral contracts, and
  compact review CLI operations. Reviews cannot approve proposals, issue
  capabilities, or mutate files.
- Added schema v22 append-only case outcome/impact receipts for goal state,
  completed/reused/refused/unresolved work, observed/executed source changes,
  stale handles and recomputation options, recovery handles, and measured
  resource/context savings. Co-movement-aware planning expands verified
  RAW/JPEG/XMP and exact/accepted-user relationship units into a new immutable
  selection; ambiguous sidecars, relationships, and attachment directories
  fail closed at planning or live preflight.
- Added schema v20 append-only `InspectionAttempt` v1 records with bounded
  subject handles, actor/tool/model provenance, inspected scope,
  findings/failures/fallbacks, and source-identity rechecks. These durable
  observations remain provider-neutral and grant no review or mutation
  authority.
- Added bounded cross-release persistent batching for an executor-owned set of
  streaming release jobs, compact release summaries, and durable resource-pause
  receipts. Lease expiry and job cancellation now close live attempts before
  recovery or cancellation changes queue state. Independent prerequisites now
  run ahead of same-tier dependents so the pinned offline BGE worker receives
  real multi-document batches. A generated 253-file release candidate proves
  early 250 + 3 releases, one worker load, executor/model batches of 2–4,
  zero upload/mutation, clean diagnostics, and idempotent resume. A
  deterministic interruption/lease-expiry test proves recovery without
  duplicate artifacts; no personal files or network calls were used.
- Added schema v19 durable pipeline microbatch release records, committed
  scan-checkpoint callbacks, targeted hash-ready release, bounded RunSpec
  pre-admission, and streaming RunSpec evidence jobs. Releases retain ordinary
  immutable selections and jobs; incomplete or non-hash-ready batches retain
  the established whole-root path.

- Added schema v18 durable Case v1: owner objective, operating mode, bounded
  constraints, status lifecycle, append-only trigger-enforced events and typed
  links to existing roots, runs, jobs, selections, cluster runs, proposals,
  and transactions. Cases never duplicate linked objects or grant proposal,
  capability, or filesystem authority.
- Added bounded pre-registration root preview (`case-root-preview`) returning
  counts, bytes, extension facets, depth/fan-out, inaccessible or placeholder
  material, and likely packages/sidecars. The preview is an observation, not
  catalog truth: it registers, indexes, hydrates, and mutates nothing.
- Added compact `case-create`, `case-show`, `case-summary`, `case-link`, and
  `case-resume` CLI operations with stable case handles, cursor paging, byte
  ceilings, and root admission through typed links. RunSpecs may declare a
  `case_id`; broader-than-case `stop_before`/`max_roots` RunSpecs are refused
  before any run is created.
- Added a checked-in CaseSpec example, case-spec contract fixtures, and
  focused migration/immutability/bounded-output/refusal-side-effect/preview/
  linking/resume/doctor/backup/export plus black-box CLI tests on disposable
  fixtures.
- Added schema v17 bounded immutable cluster runs, run-local groups and
  memberships, validation measurements, agent/owner interpretation history,
  and derived revision records. Cluster inputs pin immutable selections and
  current evidence/model-release identities; they retain no source text,
  image bytes, or dense all-pairs matrix.
- Added deterministic exact/near duplicate components, bounded blockwise
  cosine communities, density-style noise, explicitly requested fixed-count
  vector groups, and versioned late fusion for relationship, vector, filename,
  and temporal signals.
- Added compact `cluster-run`, `cluster-summary`, `cluster-show`,
  `cluster-compare`, interpretation/revision import, and cluster-selection CLI
  operations plus the installable `pfi-cluster-files` skill. Cluster selections
  remain ordinary immutable selections for targeted enrichment or shadow plans.
- Added eight checked-in ClusterSpec examples and compact cursor/byte-bounded
  bootstrap, QuerySpec, and evidence-coverage views so fresh agents can operate
  the clustering workflow without loading duplicate manifests or inspecting
  implementation code.
- Added subprocess-level ordinary-user and adversarial cluster workflow tests
  covering clean refusal, immutable reuse, intent-aware comparison, labeling,
  derived revision, ambiguity/noise selection, cluster-backed shadow planning,
  and zero approvals, transactions, or source mutation.

- Added fully offline persistent BGE Small EN v1.5 and EmbeddingGemma 300M providers with pinned model revisions, artifact hashes, preprocessing/output semantics, workflows, policies, and conservative resource declarations.
- Added schema v15 per-evaluation measurements, release-specific canonical vector ranking, and resource-aware persistent evaluation workers.
- Added root-relative hash-pinned retrieval-manifest import, a repository-safe corpus, graded retrieval fixtures, private-manifest template, and reproducible qualification script.
- Added a versioned comparison report covering Recall@k, MRR, nDCG, latency, throughput, peak worker memory, vector storage, determinism, malformed-input refusal, durable resume, unchanged-work reuse, failures, privacy, and diagnostics.
- Added a bounded private Gate-0 runner with exact-root input, private state/report enforcement, manifest-derived enrichment selection, sequential offline providers, fresh-process reuse verification, and redacted terminal output.
- Added complete candidate hash snapshots, manifest/query/byte ceilings, exact provider-release/current-content vector filtering, terminal evaluation interruption handling, and persistent-worker cleanup tests.
- Added owner-only private state/report enforcement, source-SHA-bound text extraction, exact-content/non-text candidate refusal, query-family review metrics, actionable bounded-summary handles, and one bounded resume for iCloud-only stale content reads.
- Added the aggregate-only M9 Phase-2 private qualification record without committing private paths, query text, item-level judgments, hashes, embeddings, or ledger state.
- Added the bounded native Swift/Core ML BGE challenger with exact frozen-tokenizer coverage, immutable generated-package identity, and persistent-worker protocol hardening.
- Added the public aggregate M9 Core ML runtime decision record; generated packages and owner-only qualification state remain outside Git.
- Added a public, disposable M10 end-to-end document acceptance path: OCR-evidence selection, typed proposal, preflight, exact capability limits, journaled receipt move, and undo.
- Added bounded transient M11 perceptual-hash candidate generation with deterministic pigeonhole bands, explicit candidate-pair refusal, visible comparison measurements, and retained exact dual-Hamming verification.
- Added the evidence-based M12 surface decision: a later read-only MCP adapter is the first client sequence, while a native visual-review client remains contingent on owner workflow evidence.
- Added schema v16 immutable bounded BGE document-segment vectors, tokenizer-capped local chunking, exact-content rematerialization, file-collapsed segment search, and hash-pinned segment retrieval evaluation.
- Added bounded local scan-only-PDF handling to Apple Vision OCR: sequential
  private page rendering, page/pixel/text refusal limits, and page-to-character
  locators. A public no-download OCR evaluation seam now proves immutable
  source binding and metrics plumbing without claiming model quality.
- Added a local Tesseract/Poppler scan-only-PDF OCR baseline behind the same
  resource and provenance bounds, explicitly for sequential qualification
  against Apple Vision rather than automatic fallback.

- Added disabled-by-default direct cloud JSON semantic-evidence candidates for
  OpenAI GPT-5.6 Luna, Gemini 3.5 Flash-Lite, and DeepSeek V4 Flash with
  pinned prompts, schemas, taxonomy, price books, release identity, and a
  public-only evaluation template. The engine sends only bounded local source
  chunks, validates cited JSON, and retains normalized evidence/measurements
  rather than raw responses.

### Changed

- Hardened ClusterSpec required-limit errors, persisted owner intent and
  granularity preferences, made delegated comparison preference-aware, and
  retained base-label provenance while marking non-recomputed derived geometry
  inapplicable rather than inventing cohesion.
- Established BGE Small as the provisional low-memory reference while preserving EmbeddingGemma as the private-corpus quality challenger.
- Made durable ledger evidence and bounded summary-first inspection explicit as the persistent operational memory and token-conservation boundary.
- Deferred Core ML conversion until a bounded private-corpus comparison selects a real-world winner.
- Corrected resident persistent-worker admission so cold requests retain the full model/item/reserve budget while warm requests charge only incremental item memory plus the same safety reserve.
- Selected BGE Small as the private-corpus reference after it beat EmbeddingGemma on nDCG@3, rank-one review, throughput, memory, and vector storage; held larger whole-document expansion because every long input was truncated and M10 chunk/page retrieval is the appropriate next quality test.
- Retained the pinned Python/MPS BGE provider after the Core ML public gate passed but the required owner-only retrieval confirmation stopped on incomplete/stale baseline input before native enrichment.
- Promoted the public M10 fixture from contract-only OCR coverage to a complete reviewed and recoverable document workflow while retaining hash-bound provenance and summary-first inspection.
- Replaced the all-pairs M11 pHash gate with a transient candidate map without introducing a second persisted index or changing inferred/unreviewed relationship authority.
- Kept M12 as a decision-only milestone: it changes no schema, provider, model, client, or mutation capability and preserves the existing CLI/engine and SQLite authority boundaries.
- Ran two user-authorized public-source M10 pilots outside Git and stopped at required gates: the first hit two 64-segment and one 100-page native-input refusals; the second passed native 32/32 but its eight completed Vision OCR results fell below the pinned confidence policy. Swap stayed at zero; evaluation, capability, mutation, and undo did not run; no private content or evidence entered Git.
- Removed direct Gemini/cloud provider manifests, releases, policies, runners,
  dependency extras, and cloud resource admission. Owner-directed external
  agent review remains the sole explicit external-evidence route.
- Replaced the local-document OCR policy with version 2, which permits bounded
  Apple Vision only and never auto-escalates to external agent review. Added a
  pinned Apple Vision OCR release for hash-pinned evaluation.
- Stopped the first generated non-personal scan-PDF route fixture at Apple
  Vision's 0.567 aggregate-confidence refusal under the immutable 0.70 floor.
  Swap remained zero and macOS reported no thermal/performance warning;
  Tesseract, metrics, selection, retrieval, and mutation were not run.
- Qualified the sole authorized Granite Docling MLX candidate only in external
  state, pinning its revision, complete artifact hashes, runtime, processor,
  prompt, and image/output limits. Its nine-PDF evaluation stopped at one
  malformed multi-column output and two resident-worker resource-admission
  pauses; despite 1.50 GiB peak RSS, zero swap, and no thermal warning, the
  incomplete run rejects Granite for M10. No provider was integrated and no
  other challenger was downloaded.
- Retained BGE Small source-bound segment retrieval after a non-personal,
  SHA-pinned public qualification: it achieved useful top-three results on
  10/12 reviewed long-document queries versus 2/12 whole-document vectors,
  with zero swap, no resource stop, reuse, and a clean ledger. Detailed corpus
  and evidence remain outside Git.
- Superseded the direct-cloud removal decision with an explicit, disabled,
  text-only semantic-evidence lane. It requires provider arming plus a
  per-command cloud opt-in, remains outside retrieval-vector and organization
  authority, and is public-first under a no-more-than-$3 evaluation ceiling.

## 0.3.0-rc1 - 2026-08-29 - M8 Headless Pipeline Lab

### Added

- Added the final schema-v14 architecture document and rendered PDF covering incremental baseline indexing, scan generations, iCloud hydration, evidence scope, cross-language contracts, atomic persistence, resource governance, complexity limits, persistent workers, compact agent tools, and typed run orchestration.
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
- Added generated stress and failure-injection coverage plus a disposable release-candidate demonstration spanning index, enrichment, search, immutable selection, reviewed mutation, and undo.

### Changed

- Established `main` at v0.2 commit `35f7bc5` as the reusable foundation and began `m8-headless-codex-pipeline-lab` as the explicit next-phase branch.
- Clarified that M8 remains headless and directly Codex-operated while evaluation, provider pipelines, and model selection are built; MCP and SwiftUI are deferred.
- Moved the active cursor to M8.1. Safe incremental indexing, atomic immutable evidence, resource and complexity bounds, and summary-first agent inspection now precede broad model downloads and the first personal-corpus enrichment run.
- Reconciled the README, quick start, North Star, phase, plan, implementation ledger, status, architecture, roadmap, and durable-agent read order with the M8.1 gate.
- Consolidated overlapping phase and implementation ledgers into one active release-candidate plan and one concise status document; Git and the changelog remain the detailed historical record.
- Replaced whole-run seen-file lists with generation-based disappearance reconciliation; only a complete traversal may mark unseen occurrences missing.
- Promoted Pillow and NumPy to core dependencies because deterministic thumbnails and perceptual hashes are part of baseline indexing rather than optional model enrichment.
- Replaced the legacy mutable vector read/write path with immutable artifact-bound vectors and made portable ledger export streaming and vector-payload-free.
- Retired the temporary M8 execution-hardening RFC after incorporating its surviving requirements into the final architecture, plan, status, and acceptance record.
- Validated 62 automated tests, 18 shared contract fixtures, four repository skills, two Swift provider packages, fresh schema-v14 diagnostics, and migration of a copied schema-v8 ledger without modifying the live ledger.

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
