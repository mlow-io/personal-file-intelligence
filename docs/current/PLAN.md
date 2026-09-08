# Active M11 Agent-Guided Clustering and Interpretation Plan

**Status:** Active — implementation authorized; cloud/API execution remains deferred

**Updated:** September 8, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Add a bounded, versioned clustering and interpretation layer over
PFI's existing catalog, relationships, evidence, and vectors. Codex or another
agent should be able to ask the owner intent-level questions, compare useful
cluster configurations, validate them, label and revise groups, request
targeted agent enrichment, and compile cluster-backed immutable selections
without acquiring filesystem mutation authority.

This is the only active implementation checklist. The implemented authority
remains [`../ARCHITECTURE.md`](../ARCHITECTURE.md). The prior public cloud and
OCR qualification lanes are preserved in status/evaluation history but are not
active implementation work. Direct API integration, MCP, UI, and autonomous
filesystem mutation remain deferred.

## Product contract

The design deliberately combines a rigid substrate with a flexible agent:

- SQLite remains canonical. Cluster runs, memberships, validations, labels,
  revisions, and agent enrichment are attributable derived evidence, never
  filesystem truth.
- The agent may autonomously index, enrich, compare configurations, interpret,
  label, split, merge, exclude, rerun, create selections, save rules, and
  compile shadow organization plans within declared limits.
- Before choosing configurations, the agent asks about the owner's objective,
  desired granularity, relevant signals, and ambiguity preference. If the owner
  delegates the choice, the agent compares a bounded broad/balanced/fine set
  and recommends one using validation plus representative inspection.
- Cluster configurations pin their immutable input selection, evidence kinds,
  provider/model releases, algorithms, parameters, fusion weights, seed,
  outlier policy, and resource/complexity ceilings.
- Multiple evidence spaces remain independent. Text, visual, metadata,
  temporal, exact-content, perceptual-hash, OCR, and agent-derived evidence are
  combined through versioned late-fusion configuration rather than rewritten
  into one canonical vector.
- An agent or owner may append a versioned interpretation or revision; it may
  not rewrite a completed cluster run. Owner-confirmed interpretations retain
  higher authority without deleting agent suggestions.
- Additional enrichment uses the existing bounded `external-agent` request and
  schema-validated import boundary. Codex may inspect the requested files or
  dispatch a bounded sub-agent/model review. PFI records provenance and never
  depends on a specific agent framework.
- No direct cloud/API execution is added in this phase. Existing disabled cloud
  candidates and historical qualification evidence remain untouched.
- A cluster never authorizes mutation. Organization still requires an
  immutable selection, shadow plan, exact proposal, live preflight, and a
  user-controlled plan-bound capability.

## Milestone 1 — Contracts and durable cluster state

- [x] Add repository-owned JSON Schemas and shared fixtures for a versioned
  `ClusterSpec`, cluster interpretation/revision import, and any new process
  boundary. Reject unknown fields where current contract conventions require
  it and keep provider-specific model objects out of every schema.
- [x] Add a contiguous forward-only schema migration for immutable cluster
  runs, candidate configurations, groups, memberships, validation
  measurements, interpretations, and superseding revisions.
- [x] Bind every run to one immutable selection and exact evidence/model
  release identities. Cluster-local group IDs must never imply stable identity
  across runs.
- [x] Enforce append-only completed runs and interpretations in both code and
  SQLite where practical. Repeated identical input/configuration may reuse an
  existing completed run; changed input or configuration creates a new run.
- [x] Store membership confidence, contributing signals, and compact
  explanations without duplicating source text, image bytes, or a dense
  all-pairs similarity matrix.
- [x] Extend doctor/export/backup compatibility and migration tests without
  making cluster state an alternate ledger.

Acceptance: schema migration from v16 is deterministic; malformed or
release-incompatible specs fail before work; completed state is immutable; and
portable export remains bounded and vector-payload-free.

## Milestone 2 — Bounded clustering engine and evidence fusion

- [x] Implement deterministic exact-duplicate connected components from
  current SHA-256 relationships.
- [x] Implement near-duplicate connected components from current verified
  dHash/pHash relationships while retaining thresholds and distances.
- [x] Implement bounded blockwise cosine neighbor generation over one pinned
  compatible vector release. Persist only selected neighbors/memberships and
  measurements, never an all-pairs matrix.
- [x] Implement embedding-neighbor communities and a density-oriented mode
  that can leave uncertain items as noise. Add a
  fixed-count mode only for an explicitly requested approximate category count.
- [x] Implement versioned late fusion for compatible normalized vector,
  including text, visual, metadata/filename, temporal proximity, and existing
  exact/perceptual relationships. Do not concatenate incompatible raw vectors
  into a new canonical representation.
- [x] Declare and enforce item, vector-byte, neighbor, comparison, memory,
  runtime, and candidate-configuration ceilings before expensive execution.
  Work beyond a limit must refuse or pause without partial completed state.
- [x] Record deterministic seeds, library/runtime identities, dimensions,
  candidate counts, comparisons, vector bytes read, latency, and peak-resource
  measurements needed for reproduction.

Acceptance: identical inputs/configuration produce identical memberships;
wrong releases/dimensions fail closed; sparse and dense cases respect explicit
budgets; exact duplicates remain distinguishable from inferred similarity; and
interruption never creates a completed partial run.

## Milestone 3 — Comparison and validation

- [x] Add bounded validation covering clustered coverage/noise, cluster-size
  distribution, cohesion, separation, configuration stability, exact/near
  duplicate consistency, exemplar-to-member retrieval consistency, ambiguous
  membership, and evidence availability.
- [x] Treat generic geometric scores as diagnostics, not automatic product
  truth. Record metric applicability and refuse misleading comparisons across
  incompatible selections or evidence releases.
- [x] Add `cluster-compare` over a small declared candidate set. Produce
  compact rows for broad/balanced/fine or owner-specified alternatives and
  retain stable handles for targeted drill-down.
- [x] Select bounded representative exemplars, boundary members, nearest
  neighboring groups, and outlier handles deterministically for agent inspection.
- [x] Add a labelability/organization-utility interpretation contract through which an
  agent records whether a group supports a specific grounded label or coherent
  shadow action. Do not fabricate an automatic semantic score from geometry.

Acceptance: comparison explains why a candidate is preferable for the stated
objective, exposes tradeoffs and ambiguity, and can explicitly retain no
winner when the evidence is inadequate.

## Milestone 4 — Agent interpretation, revision, and enrichment loop

- [x] Let agents append suggested labels, categories, descriptions,
  confidence, supporting exemplars, alternatives, split/merge/exclusion
  proposals, and missing-evidence requests with provider/model/version
  provenance and explicit `agent-suggested` authority.
- [x] Let owner-confirmed interpretations supersede suggestions without
  deleting history. Never use an agent label as an owner correction.
- [x] Implement derived revisions that merge, split, relabel, exclude, or
  reweight a prior run while preserving the base run and recording exact
  operations. Revisions must not silently rewrite memberships.
- [x] Identify low-confidence and outlier subsets
  and compile them into immutable selections suitable for targeted enrichment.
- [x] Reuse the existing `external-agent` job boundary: cluster-backed
  immutable selections can be passed to a bounded job or sub-agent review and
  its validated JSONL results still import against durable job items.
- Selective invalidation and retained-history recomputation reporting is
  promoted to Milestone 9 so it is implemented with the shared case impact
  lifecycle rather than as a cluster-only exception.
- [x] Compile one or more cluster groups into an immutable file selection.
  Cluster interpretation may feed QuerySpec/OrganizationSpec and shadow
  planning, but never proposal approval or execution.

Acceptance: an agent can inspect ambiguity, request bounded additional
evidence, import attributable results, rerun the affected analysis, and explain
whether the revision improved the grouping without touching source paths.

## Milestone 5 — Agent-facing CLI and skill

- [x] Add compact JSON CLI operations equivalent to `cluster-run`,
  `cluster-show`, `cluster-summary`, `cluster-compare`, interpretation/revision
  import, and `cluster-selection`. Final names may follow established PFI
  conventions but must remain typed and scriptable.
- [x] Make summaries the default interface: counts, validation,
  exemplars, outliers, ambiguity, truncation, byte counts, and continuation
  cursors precede raw membership rows.
- [x] Add `pfi-cluster-files`, install it through the repository skill
  installer, and validate its metadata. The skill must ask intent-level
  questions rather than algorithm jargon and may accept delegated choice.
- [x] Teach the skill to inspect existing evidence first, propose a bounded
  comparison, avoid unnecessary embedding, interpret exemplars, request
  targeted enrichment, label/revise groups, and create immutable selections.
- [x] Teach the skill to stop before mutation and hand a selected result to the
  existing organization skill only for shadow planning and explicit review.
- [x] Keep RunSpec integration optional until real use shows which cluster
  operations deserve a stable preset. Do not add a general DAG or arbitrary
  executable clustering DSL.

Acceptance: a fresh Codex session can use bounded summaries and stable handles
to complete the clustering loop without reconstructing the catalog or loading
all memberships into context.

## Milestone 6 — Workflow hardening from agent role-play

- [x] Fix ClusterSpec validation so every omitted or malformed required limit,
  including `max_candidate_configurations`, fails with a concise structured
  contract error rather than a Python traceback. Keep refusal side effects at
  zero and cover the public CLI path with regression tests.
- [x] Add checked-in broad, balanced, fine, exact-duplicate, near-duplicate,
  text-segment, visual, and late-fusion ClusterSpec examples. Link them from
  `cluster-run --help` and the clustering skill so a fresh agent does not need
  to infer the contract from source or repeated failures.
- [x] Add compact/bootstrap-summary and bounded/cursor forms for bootstrap,
  query, and evidence-coverage output. Avoid returning both a full item list
  and a duplicate absolute-path selection manifest when stable handles and a
  bounded summary suffice.
- [x] Preserve applicable base-run labels and interpretation provenance in
  derived-run summaries. A relabel/merge/split/exclude revision must not report
  invented perfect cohesion or another recomputed geometric metric when no
  similarity computation occurred; mark such metrics inherited or
  inapplicable with an explicit reason.
- [x] Make cluster comparison account for the stated intent and granularity
  preference when presenting a recommendation. Geometry remains diagnostic,
  but a request for a practical-middle grouping must not silently recommend a
  broad result solely because it maximizes coverage.
- [x] Persist the owner objective, granularity, signal preference, and ambiguity
  policy in ClusterSpec when supplied. The skill remains responsible for asking
  the questions; the ledger must retain the answers used to choose candidates.
- [x] Convert the successful ordinary-user and adversarial disposable role-play
  scenarios into repeatable black-box acceptance tests. Prove bounded refusal,
  reuse, labeling, ambiguity selection, revision, cluster-backed selection,
  shadow planning, zero approvals/transactions, and unchanged source paths.

Acceptance: a fresh agent can discover and execute the workflow without
reading implementation code; routine outputs remain bounded; malformed input
fails cleanly; derived summaries do not overclaim; and a delegated comparison
respects the owner's recorded intent.

## Milestone 7 — Durable case envelope and bounded admission

- [x] Add a thin, durable Case v1 containing the owner objective, operating
  mode, constraints, status, and append-only events. A case links existing
  roots, pipeline runs, jobs, selections, cluster runs, proposals, and
  transactions; it does not duplicate them or grant authority. Inspection,
  decision, capability, and outcome link types arrive with their durable
  objects in Milestone 9.
- [x] Add bounded pre-registration root/tree preview with counts, bytes, type
  facets, depth/fan-out, inaccessible or placeholder material, and likely
  packages/sidecars. Preview remains observation rather than catalog truth.
- [x] Add compact `case-create`, `case-show`, `case-summary`, `case-link`, and
  `case-resume` operations with stable handles and cursor/byte limits.
- [x] Attach RunSpecs and subsequent derived work to a case without turning
  the case into a general DAG or a second scheduler.

Acceptance: a fresh agent can resume the user's objective and bounded scope by
one case handle, preview a root before admission, and reach every associated
currently implemented technical object without reconstructing the workflow
from conversation.

## Milestone 8 — Bounded streaming admission and batch execution

**Current implementation note (September 8):** schema v20 persists run-owned
microbatch release records and append-only inspection attempts. An admitted
RunSpec hashes a committed catalog batch, creates an immutable selection and
ordinary evidence job, and executes it while scanning remains in progress.
Compatible persistent items from the explicitly owned release jobs can share
one bounded batch while retaining their own leases, attempts, validation, and
completion transactions. Retryable resource pressure is a durable pause: its
job attempt and workflow receipt persist, the RunSpec remains resumable, and
the executor does not spin a second attempt in the same session. Expired
leases and cancellations likewise close their live attempt receipts before
the item/job state changes. Independent prerequisites are scheduled ahead of
same-tier dependents so a persistent provider can claim newly-ready work as a
real batch. `scripts/m8_release_candidate.py` proves this through the pinned,
offline BGE Small provider over 253 generated non-personal files: two early
releases (250 + 3), one worker, executor and model batches of 2–4, zero
uploads, no mutation records, clean doctor, and a no-op resume. A deterministic
interruption test expires a live four-item batch and proves resumed completion
without repeated artifacts. Incomplete or non-hash-ready input still follows
the established whole-root path.

- [x] Preserve one durable job item per file/evidence obligation, but claim and
  execute bounded temporary batches of compatible ready items grouped by
  provider release, evidence kind, configuration, modality, and resource class.
- [ ] Replace global baseline/workflow barriers with dependency-driven release:
  committed catalog microbatches permit metadata/hash work, stable hashes
  release extraction or visual preprocessing, and committed upstream evidence
  releases downstream enrichment immediately.
- [ ] Enforce combined batch item, source-byte, decoded-size, output/vector,
  memory, runtime, and complexity limits. Validate each result independently,
  commit successes in short batched transactions, and retry only failed items.
- [x] Keep one persistent worker per admitted model release across compatible
  jobs in an executor session. Permit overlap only when the resource governor
  admits it; keep large competing GPU models, canonical writes, and final
  disappearance reconciliation serialized by default.
- [x] Add backpressure, cancellation, crash/resume, lease recovery, and
  per-batch/per-item measurements. Prove early release, multi-item dispatch,
  one worker load, interruption recovery, and no-op resume on a real local
  provider before broadening the executor.
- [ ] Add database-round-trip, coverage-SQL, and JSON-vector-transport tracing
  only if a larger measured corpus identifies them as the next bottleneck.

Acceptance: one bounded directory case begins eligible enrichment before the
complete scan finishes, batches ordinary provider work without weakening
per-item durability, preserves completed progress across interruption, avoids
unnecessary model reloads, and cannot mark disappearances from a partial scan.

## Milestone 9 — Inspection, review, co-movement, and impact lifecycle

- [x] Persist bounded `InspectionAttempt` records with subject handles, reason,
  actor/model, tool/version, inspected pages/frames/ranges, failures,
  fallbacks, findings, and source-identity recheck.
- [x] Add a case-scoped typed review inbox for ambiguity, conflicting or
  missing evidence, enrichment requests, cluster decisions, compound-file
  uncertainty, and organization choices. Review resolution is attributable
  but never equivalent to proposal approval or capability issuance.
- [x] Model verified and ambiguous co-movement units such as RAW/JPEG and Live
  Photo pairs, XMP sidecars, subtitles, bundles, and attachment directories.
  Proposal compilation/preflight must expand, request review, or refuse a
  partial action rather than merely record a relationship.
- [x] Add bounded case outcome and dependency-impact receipts covering goal
  satisfaction, completed/reused/refused/unresolved work, observed or executed
  source changes, affected handles, stale derived views, recomputation options,
  recovery/undo handles, and resource/context savings.
- [x] Recompute only derived views invalidated by new evidence. Preserve prior
  results and report why each dependent selection, cluster, rule, or proposal
  is current or stale.

Acceptance: agent enrichment and interpretation remain flexible and durable,
owner decisions are visible, unsafe partial co-movement actions fail closed,
and the user can tell what changed, what became stale, and whether the case
objective was met.

The complete cross-cutting design is
[`CASE_AND_STREAMING_EXECUTION.md`](CASE_AND_STREAMING_EXECUTION.md).

**Current implementation note (September 8):** schema v21 adds immutable
case-scoped review items and append-only attributable decisions, returned by a
cursor/byte-bounded inbox. Schema v22 adds append-only outcome/impact receipts.
Neither surface approves a proposal, mints a capability, or mutates a source.
Verified exact/accepted-user relationships and deterministic same-directory
RAW/JPEG/XMP units expand a proposal into a new immutable selection; unpaired
sidecars, ambiguous relationships, and attachment directories refuse at
planning or live preflight. `impact-report` now derives only the related
current/stale selections, cluster runs, rules, and proposals from explicit
source or artifact handles without writing a second state graph.
`impact-recompute` refreshes exactly one named target through its existing
immutable path and never walks dependents or acts on the filesystem.

## Milestone 10 — Required local visual-embedding qualification

- [ ] Treat a local image embedding model as a required PFI evidence lane,
  independent of whether pHash, metadata, or filenames appear sufficient on a
  small pilot. Deterministic hashes remain the duplicate tier; semantic visual
  embeddings serve retrieval, clustering, and agent interpretation.
- [ ] Freeze the existing pinned SigLIP2 Base 224 revision, processor contract,
  image and text preprocessing, pooling/normalization, dimensions, license,
  and complete artifact hashes before qualification. The initial model
  download remains one explicit owner-authorized action and stays outside Git.
- [x] Replace the per-item `command-json` implementation with a bounded
  persistent worker that loads the model once, announces immutable runtime and
  release identity, accepts capped batches, emits heartbeats/results, and
  unloads at the run boundary. It must use the same pinned Python environment
  as the engine and preserve zero-upload local execution.
- [x] Prove both sides of the shared SigLIP space: normalized image embeddings
  for indexing/clustering and normalized text-query embeddings for text-to-image
  retrieval. Reject preprocessing, dimension, release, or normalization drift.
- [ ] Build a public or generated mixed-image qualification corpus containing
  exact duplicates, transformed near duplicates, semantically related but
  visually different items, screenshots, documents, event-like groups,
  outliers, misleading filenames/dates, and hard negatives. Keep reviewed
  retrieval and grouping judgments outside personal state.
- [ ] Compare at least pHash-only, SigLIP-only, metadata/temporal, and fused
  configurations. Measure image-to-image grouping, text-to-image Recall@k,
  cluster stability, duplicate consistency, labelability, ambiguity/noise,
  cold/warm latency, throughput, peak RSS, vector storage, swap, and refusal
  behavior under the interactive profile.
- [ ] Select and register a default local visual release only when it meets
  predeclared quality and 16 GiB host-safety gates. If SigLIP2 fails, record the
  failure and qualify at most one explicitly approved local challenger rather
  than falling back to “no image embeddings” because deterministic signals
  happened to work on the fixture.
- [ ] Prove fresh-run zero-work reuse, content-scoped reuse for exact duplicate
  bytes, bounded cluster summaries, text-to-image search, and no model reload
  per image during an ordinary visual job.

Acceptance: PFI has one measured, pinned, local visual-embedding path that is
useful for semantic search and clustering, remains responsive on this Mac,
reuses unchanged evidence, and never conflates semantic similarity with exact
or perceptual duplicate identity.

## Milestone 11 — End-to-end qualification and owner pilot

- [ ] Build a deterministic mixed-document fixture with known duplicate,
  topical, boundary, and unrelated cases. Compare at least three relevant
  configurations and prove label, revision, enrichment-request, selection, and
  shadow-plan behavior.
- [ ] Build a deterministic mixed-image fixture with exact duplicates,
  perceptual near duplicates, visually related groups, screenshots, outliers,
  and misleading metadata. Use the qualified local visual release rather than
  synthetic vectors for the final visual acceptance path.
- [ ] Run both fixtures under declared interactive limits and prove fresh-run
  reuse, interruption behavior, bounded outputs, clean doctor, and no source
  mutation.
- [ ] After fixture acceptance, receive direction for one owner-selected,
  backed-up, explicitly bounded pilot root. Ask the owner about objective,
  granularity, relevant signals, and ambiguity policy before choosing the
  candidate matrix.
- [ ] Compare broad/balanced/fine or owner-selected candidates, label useful
  groups, isolate ambiguous items, perform one targeted agent/sub-agent
  enrichment round, and record the before/after comparison privately.
- [ ] Compile one cluster-backed selection and one shadow organization plan.
  Do not create approval or mutate files during cluster qualification.

Acceptance: the agent finds a useful validated grouping or explicitly records
that no candidate is adequate; targeted enrichment is attributable and
bounded; agent summaries materially reduce raw manifest/context exposure; and
the pilot ends with source files unchanged.

## Deferred work

- Direct API/cloud enrichment execution and provider selection
- Read-only MCP adapter
- Native UI or visual cluster browser
- Whole-Mac or unattended archive clustering
- Server-scale vector infrastructure or approximate-nearest-neighbor service
- Automatic model downloading without an explicit owner-approved workflow
- Autonomous proposal approval, filesystem mutation, overwrite, or purge

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src examples/providers providers scripts
bin/pfi --help
python3 scripts/install_skills.py --codex --no-claude
bin/pfi doctor
git diff --check
git status --short
```
