# Active M14 Task-Oriented Agent Surface Plan

**Status:** M14 complete (all tracks checked, commit `fb39627`); M15 execution plan active below — implementation not started.
**Updated:** September 19, 2026
**Branch:** `develop` (mirrored to `main`)

## Objective

Rework PFI so normal agent use is task-oriented and case-driven: the agent interprets owner intent; PFI owns deterministic workflow orchestration, state, resumability, validation, and safe mutation. Fix the known correctness blockers first; prove the slice with black-box evidence, not self-scored simulations.

## Completed Milestones (Archived)

- **M1–M8:** Headless streaming pipeline, schema v16, receipts, crash recovery.
- **M9–M11:** Private embeddings (BGE Small), offline qualification, agent-guided clustering.
- **RM-1–RM-8:** Nested roots, companion co-movement, native Trash, APFS clonefile, `pfi tree`, probe hashing + `.pfiignore`, query micro-DSL, pilot harness.
- **M12:** Owner pilot tracks 12A/12B/12C (adversarial fixtures, `~/Downloads` pilot, agent simulation — since replaced in M14 Track E).
- **Track 13:** Read-only MCP adapter (`src/pfi/mcp_server.py`, `bin/pfi-mcp`).

## M14 Execution Tracks (complete)

- [x] **Track A — Correctness blockers:** probe hashes never verified identity (global collision promotion; filters at every identity assertion); selective invalidation flags newly eligible files (`file_matches_query_spec`). Regression tests added, not patched.
- [x] **Track B — Agent contract:** `pfi context` / `pfi capabilities` / `pfi explain`; versioned `agent-*.v1.json` schemas; byte ceiling on serialized output; stable error taxonomy with recovery commands; `next_actions` computed by PFI from case state and never advertising unavailable commands.
- [x] **Track C — Task façade vertical slice:** nested exact-duplicate organization through `start → inspect → find → organize (shadow) → review → apply (exact hash) → verify → undo`, all case-linked; preserve/flatten structures, in/out-of-root destinations, deterministic collision suffixes, compound-unit co-movement, subtree isolation, package/symlink/placeholder/permission/source-changed safety. Case v1 reused (no new authority, no migration).
- [x] **Track D — Canonical skill:** `skills/pfi` operational protocol; five legacy skills redirect; install script + README/CLAUDE references updated; contract test guards content.
- [x] **Track E — Black-box harness:** subprocess-only actor (no `pfi` imports, statically enforced), simulated owner on actor-visible data only, telemetry with real byte/exit/error-code evidence and `token_usage: null`, eight scenarios incl. cold resume; fake self-scored simulation deleted.

## Acceptance (met)

1. Both blockers have reproducing regression tests and fixes. ✓
2. `context`/`capabilities`/`explain` stable and byte-bounded. ✓
3. Duplicate-organization slice works end to end through the façade (subprocess tests + manual run). ✓
4. A fresh process continues from a case id with no transcript (harness cold-resume scenario). ✓
5. Canonical skill installed/redirected; old skills redirect cleanly. ✓
6. Simulation replaced by a subprocess-only harness; actor path imports no PFI and runs no SQL. ✓
7. Full suite green: 272/272. ✓
8. Documentation reflects reality and claims no unimplemented agent validation. ✓

## M15 Execution Plan — Semantic Organization on the Task Surface (active)

**Status:** Active — planning complete, implementation not started.
**Decided by owner 2026-09-19:** next capability is semantic organization; PFI must serve any agent (contract-only coupling); target corpus is small folders + large media trees + whole-home subsets; trials run a GLM-5.3-Flash actor with strict token budgets, plumbing before breadth.
**Base:** M14 commit `fb39627` (task façade, agent contract, black-box harness).

### Principles (inherited, non-negotiable)

- Reuse the engine (jobs/providers/clusters/plans); façades orchestrate, never duplicate. SQLite stays canonical; providers never write the ledger.
- Cases stay non-authorizing; the M14 safety chain (immutable selection → exact plan hash → live preflight → single-use capability → journaled undo) is unchanged for every new strategy.
- `capabilities` stays honest: a verb flips to supported only when its workflow works end to end through the façade with tests.
- Bounded envelopes everywhere; no full manifests; errors coded with recovery commands.
- Token discipline for trials: small fixtures, few runs, hard caps; no sweeps without an explicit owner ask.

### Track 15A — Make `pfi enrich --case` real

- [ ] A1. Coverage-driven orchestration: `enrich` computes `evidence_coverage` over the case's admitted roots (`create_evidence_job` accepts `root_id` directly — no pre-built selection needed), selects the cheapest-sufficient set from the bundled workflows (`basic-document-organization`, `scanned-document-ocr`, `media-fingerprints`, `text-retrieval-*`), creates evidence jobs via the existing `create_evidence_job` (default policy, `--resource-profile interactive|balanced|overnight` passthrough), links jobs to the case, executes the builtin-provider slice, and reports a bounded before/after coverage delta. Two prerequisites verified against the engine:
  - **Bootstrap:** the task façade never invokes `bootstrap` today; a fresh state dir has no registered workflows, so `enrich` would vacuously find nothing. The enrich path (or `inspect`) must ensure bundled workflows/providers/policies are loaded — idempotently, engine-owned.
  - **On-demand identity verification:** content-scoped evidence requires verified SHA-256 (M14 invariant; probe/NULL hashes are ineligible). `enrich` must bounded-upgrade exactly the files it will enrich (reusing the M14 `find` upgrade helper), never a blanket full-hash of the root.
- [ ] A2. Resumability: `pfi context` reports enrichment progress (ready/missing/failed/pending counts per workflow); re-invoking `enrich` continues durable jobs rather than recreating them.
- [ ] A3. Honest scope: only workflows the façade actually orchestrates are advertised; model-dependent workflows (embeddings, OCR) activate only when their providers are available. Verified on this host: torch and sentence-transformers import and BGE weights are cached from the M9/M11 qualifications, so vector workflows are expected to run locally — but availability is probed per machine, and absence degrades to skipped-with-reason, never to silent weaker evidence.
- [ ] A4. Acceptance: subprocess tests — (1) enrich a mixed txt/pdf fixture raises coverage for `basic-document-organization`; (2) a job interrupted mid-run resumes cold from `--case` only; (3) outputs bounded and coded; (4) `capabilities` reflects the new support; (5) no provider writes outside the engine path (existing invariant tests stay green).

### Track 15B — `pfi organize --strategy semantic`

- [ ] B1. Readiness gate: `organize --strategy semantic` requires sufficient evidence coverage (15A); otherwise it returns a coded `PFI_EVIDENCE_MISSING` with `next_actions` pointing at `enrich`.
- [ ] B2. Clustering: builds an immutable selection over the case roots, runs a bounded cluster run (existing `run_cluster`, selection-pinned with `max_items`/`max_runtime_seconds`) fusing verified identity + text evidence + filename/time signals; surfaces groups as case review items (`decisions_needed`) — accept / merge / split / exclude via the existing review machinery. Signal honesty: when vector evidence is absent the grouping runs on deterministic + lexical signals and the review output says which signals were fused — never presents a weaker grouping as a stronger one.
- [ ] B3. Compilation: owner-confirmed groups map to destination folders (owner names the top-level destination; group names derived from owner-confirmed interpretations, never invented silently); then the standard shadow → review → exact-hash apply → verify → undo chain.
- [ ] B4. Fold in M14 hardening: persist a preflight marker so `ready_for_review` is derivable in context, and clean up emptied destination directories on undo. The marker is an append-only case event — no schema migration (ADR-007/027 compliance).
- [ ] B5. Acceptance: topical fixture (finance docs, photos, code) organized by confirmed topic; ambiguous groups block apply until decided; refusal paths coded; full undo restores the tree. Review must scale both ways the owner uses it: full per-group review for small jobs, and category totals + stable sample paging for archives (deterministic group ordering so spot-checks are reproducible).

### Track 15C — Multi-root cases, exclusions, and large-tree posture

- [ ] C1. Façade-level folder exclusions: `pfi start --exclude PATTERN` (repeatable), persisted with the case and applied at scan time alongside the scanner's built-in pruning (`node_modules`, `.git`, `.venv`/`venv`, `__pycache__`, `.DS_Store`, `DerivedData`, `target`, `dist`, `build`) and the root's `.pfiignore`/`.gitignore`; exclusions appear in `pfi context` so agents and owners can see what was kept out. Today exclusions exist only as root-level dotfiles — invisible to the case (and nested `.pfiignore` files are not read at all).
- [ ] C2. Multi-root `start`/`inspect`/`find`: several admitted roots per case (bounded by `max_roots`), duplicates across roots with a deterministic, documented keeper policy (fewest path segments, then root registration order, then lexicographic). Roots must stay disjoint — nested-root rejection stands.
- [ ] C3. Large-root admission: case previews are capped (20k entries default, 100k hard) and currently block case creation on giant roots. Provide guided subtree decomposition into disjoint bounded roots, or an owner-acknowledged preview override with explicit counts — never a silent truncation. Document the whole-home-subset pattern (which roots, which exclusions).
- [ ] C4. Large-media-tree gate: synthetic scale fixture sized for CI sanity — file-count-heavy tree (thousands of small files) plus a handful of genuinely large files, rather than literal multi-GB of bytes; marked as an opt-in slow gate so the default suite stays ~60s. Asserts: `inspect` resumable after interruption (kill mid-scan, resume via case), probe-first hashing confirmed (verified identity bought only on collision/claim), context envelope stays within byte bounds, duplicate claim path completes within a stated time budget.
- [ ] C5. Acceptance: two-root dedup e2e through the façade; exclusions honored end to end (excluded tree never cataloged, visible in context); giant-root admission path exercised; interrupted inspect resumes; perf numbers recorded in `docs/evaluations/`.

### Track 15D — Agent-agnostic handoffs

- [ ] D1. Harness scenario: actor A (one type) advances a case; actor B (different type) continues from `pfi context --case` alone to completion; deterministic oracle as usual.
- [ ] D2. Canonical skill gains a short "handoff" section (the case is the shared memory; no prose transcripts needed).

### Track 15E — GLM-5.3-Flash trial plumbing (budget-capped)

- [ ] E1. `ExternalActor` adapter per the harness protocol: drives `bin/pfi` subprocesses from a model loop; emits per-run token usage into `token_usage` (real numbers only); config via environment (endpoint/model), never hard-coded. E1/E2 are testable end to end with a mock actor — no API key or network needed.
- [ ] E2. Hard caps enforced by the runner: ≤30 commands/trial, ≤3 trials per invocation, small fixtures only, telemetry written under `.generated/agent_trials/`.
- [ ] E3. One careful smoke run after 15A lands (dedup scenario through the task surface), results recorded. Prerequisite flagged for the owner at that point: working API access to GLM-5.3-Flash supplied via environment. The five-skill-vs-one-skill A/B stays deferred until the owner asks.

### Track 15F — Date-bucket organization (`organize --strategy date`)

Owner-selected 2026-09-19: year/month subbuckets wanted in tandem with semantic grouping, and photo archives get immediate value from date organization alone.

- [ ] F1. Deterministic destination buckets (year, year/month, year/quarter) resolved at compile time from file timestamps (`--date-source modified|created`, with the documented caveat that copied files carry copy-time mtimes; an EXIF-original-date source is a later evidence-driven refinement, not fs metadata). Templates resolve into concrete destinations inside the plan hash; composes with preserve/flatten and the full M14 safety chain. No evidence dependency — can land independently of 15A/15B.
- [ ] F2. Composition: semantic topic folders containing date subbuckets (or the reverse), owner-chosen depth; group naming stays owner-confirmed when semantic, deterministic when date-only.
- [ ] F3. Acceptance: date-only e2e on a mixed fixture (files land in year/month buckets, undo restores byte-for-byte); review shows a bucket-distribution summary instead of per-file lists; composition smoke once 15B lands.

### Sequencing and gates

1. 15A first (foundation; token-cheap). 15F (date buckets) has no evidence dependency and can land alongside 15A — it is the fastest real-world win for photo archives and mixed messes. 15E plumbing (E1/E2, mock-tested) may proceed in parallel but its real run (E3) waits for 15A.
2. 15B after 15A (semantic needs evidence). 15C can interleave. 15D last (needs ≥2 actor types, i.e., 15E).
3. One commit per completed track, mirrored to `main` by fast-forward, PLAN/STATUS/CHANGELOG updated at each track boundary.
4. M14 leftovers inherited here: `ready_for_review` derivation and empty-dir cleanup (B4); cross-volume host testing remains deferred (engine EXDEV path covered by existing tests).

### M15 acceptance (milestone gate)

- [ ] `pfi enrich --case` raises real evidence coverage end to end, resumes cold, and reports bounded progress through `pfi context`.
- [ ] `pfi organize --strategy semantic` completes the full chain (cluster → owner-confirmed groups → shadow plan → exact-hash apply → verify → undo) on a topical fixture, with ambiguous groups blocking apply until decided.
- [ ] Multi-root cases dedupe across roots with the documented keeper policy; the large-tree gate passes with recorded numbers in `docs/evaluations/`.
- [ ] Two different actor types hand off one case through case state alone.
- [ ] One budgeted real GLM-5.3-Flash trial with genuine token telemetry, or an explicitly recorded blocker (e.g., no API access).
- [ ] Canonical skill, `capabilities`, and `pfi explain` reflect every new surface; the full suite is green; docs claim nothing unimplemented.
