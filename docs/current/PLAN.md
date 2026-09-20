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

- [ ] A1. Coverage-driven orchestration: `enrich` computes `evidence_coverage` over the case's admitted roots, selects the cheapest-sufficient set from the bundled workflows (`basic-document-organization`, `scanned-document-ocr`, `media-fingerprints`, `text-retrieval-*`), creates evidence jobs via the existing `create_evidence_job` (default policy, `--resource-profile interactive|balanced|overnight` passthrough), links jobs to the case, executes the builtin-provider slice, and reports a bounded before/after coverage delta.
- [ ] A2. Resumability: `pfi context` reports enrichment progress (ready/missing/failed/pending counts per workflow); re-invoking `enrich` continues durable jobs rather than recreating them.
- [ ] A3. Honest scope: only workflows the façade actually orchestrates are advertised; model-dependent workflows (embeddings, OCR) activate only when their local providers are available, otherwise surfaced as skipped-with-reason.
- [ ] A4. Acceptance: subprocess tests — (1) enrich a mixed txt/pdf fixture raises coverage for `basic-document-organization`; (2) a job interrupted mid-run resumes cold from `--case` only; (3) outputs bounded and coded; (4) `capabilities` reflects the new support; (5) no provider writes outside the engine path (existing invariant tests stay green).

### Track 15B — `pfi organize --strategy semantic`

- [ ] B1. Readiness gate: `organize --strategy semantic` requires sufficient evidence coverage (15A); otherwise it returns a coded `PFI_EVIDENCE_MISSING` with `next_actions` pointing at `enrich`.
- [ ] B2. Clustering: builds an immutable selection over the case roots, runs a bounded cluster run (existing `run_cluster`) fusing verified identity + text evidence + filename/time signals; surfaces groups as case review items (`decisions_needed`) — accept / merge / split / exclude via the existing review machinery.
- [ ] B3. Compilation: owner-confirmed groups map to destination folders (owner names the top-level destination; group names derived from owner-confirmed interpretations, never invented silently); then the standard shadow → review → exact-hash apply → verify → undo chain.
- [ ] B4. Fold in M14 hardening: persist a preflight marker so `ready_for_review` is derivable in context; clean up emptied destination directories on undo.
- [ ] B5. Acceptance: topical fixture (finance docs, photos, code) organized by confirmed topic; ambiguous groups block apply until decided; refusal paths coded; full undo restores the tree.

### Track 15C — Multi-root cases and large-tree posture

- [ ] C1. Multi-root `start`/`inspect`/`find`: several admitted roots per case (bounded by `max_roots`), duplicates across roots with a deterministic, documented keeper policy (fewest path segments, then root registration order, then lexicographic).
- [ ] C2. Large-media-tree gate: synthetic multi-GB fixture — `inspect` resumable after interruption (kill mid-scan, resume via case), probe-first hashing confirmed (verified identity bought only on collision/claim), context envelope stays within byte bounds, and the duplicate claim path completes within a stated time budget.
- [ ] C3. Acceptance: two-root dedup e2e through the façade; interrupted inspect resumes; perf numbers recorded in `docs/evaluations/`.

### Track 15D — Agent-agnostic handoffs

- [ ] D1. Harness scenario: actor A (one type) advances a case; actor B (different type) continues from `pfi context --case` alone to completion; deterministic oracle as usual.
- [ ] D2. Canonical skill gains a short "handoff" section (the case is the shared memory; no prose transcripts needed).

### Track 15E — GLM-5.3-Flash trial plumbing (budget-capped)

- [ ] E1. `ExternalActor` adapter per the harness protocol: drives `bin/pfi` subprocesses from a model loop; emits per-run token usage into `token_usage` (real numbers only); config via environment (endpoint/model), never hard-coded.
- [ ] E2. Hard caps enforced by the runner: ≤30 commands/trial, ≤3 trials per invocation, small fixtures only, telemetry written under `.generated/agent_trials/`.
- [ ] E3. One careful smoke run after 15A lands (dedup scenario through the task surface), results recorded; the five-skill-vs-one-skill A/B stays deferred until the owner asks.

### Sequencing and gates

1. 15A first (foundation; token-cheap). 15E plumbing may proceed in parallel but its real run waits for 15A.
2. 15B after 15A (semantic needs evidence). 15C can interleave. 15D last (needs ≥2 actor types, i.e., 15E).
3. One commit per completed track, mirrored to `main` by fast-forward, PLAN/STATUS/CHANGELOG updated at each track boundary.
4. M14 leftovers inherited here: `ready_for_review` derivation and empty-dir cleanup (B4); cross-volume host testing remains deferred (engine EXDEV path covered by existing tests).
