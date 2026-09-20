# Active M14 Task-Oriented Agent Surface Plan

**Status:** M14 complete (all tracks checked); successor scope proposed below.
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

## M15 Direction (owner-selected 2026-09-19; not started)

Goal: **semantic organization** ("organize by project/topic/year" over file content) on the task surface, usable across any agent, at small-folder / large-media-tree / whole-home-subset scale. Trials run a GLM-5.3-Flash actor with strict token budgets — plumbing before breadth.

- [ ] **Track 15A — Enrich façade:** make `pfi enrich --case` real orchestration over the existing job/provider machinery (PFI owns cheapest-sufficient ordering: lexical/text extraction before models); bounded progress surfaced through `pfi context`; resumable by case.
- [ ] **Track 15B — Semantic-organize façade:** `pfi organize --strategy semantic` — content clustering over enriched evidence, owner confirmation of groups through `decisions_needed`/review, then the existing shadow → review → exact-hash apply chain. Depends on 15A.
- [ ] **Track 15C — Multi-root + scale posture:** multi-root cases and `find` (whole-home subsets); large-media-tree gates — resumable `inspect` over a synthetic multi-GB tree, probe/verified hashing policy tuned so verified identity is bought only where claims need it.
- [ ] **Track 15D — Agent-agnostic handoffs:** cross-agent cold-resume trials (different actor types continuing one case from case state alone) added to the black-box harness.
- [ ] **Track 15E — GLM-5.3-Flash trial plumbing (budget-capped):** external-actor adapter per the harness protocol; small fixtures, few scenarios, hard caps on commands/bytes per trial; record real token telemetry; no mass A/B until plumbing is proven.

Gate: land M14 as a commit before building M15 on top. Deferred from M14 that M15 inherits where relevant: empty-dir cleanup after undo, `ready_for_review` derivation, cross-volume host testing.
