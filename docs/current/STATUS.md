# Active M14 Task-Oriented Agent Surface Status

**Updated:** September 19, 2026
**Branch:** `develop` (mirrored to `main` via fast-forward)
**Active Head:** Commit `develop` | Schema Migration: `v23` (no new migration in M14)
**Test Suite:** 272/272 passing (`PYTHONPATH=src python3 -m pytest -q`, ~64s)
**Black-Box Harness:** `python3 scripts/run_agent_trial.py --scenario direct_directory` (plumbing validation only; not an agent-discovery claim)

---

## 1. Current Operational Cursor

**Active plan: M15 (semantic organization on the task surface) — planning complete in `PLAN.md`, implementation not started.** Owner decisions 2026-09-19: semantic organization is the next capability; any/multiple agents must be able to drive PFI (contract-only coupling); corpus targets are small folders, large media trees, and whole-home subsets; GLM-5.3-Flash agent trials run plumbing-first under strict token budgets.

Milestone M14 (five tracks) is implemented and green. Normal agent operation is now task-oriented and case-driven: one canonical skill, ten task verbs, and a versioned byte-bounded context contract. The prior M12/Track 13 work (owner pilot, adversarial fixtures, read-only MCP adapter) remains intact underneath.

1. **Track A (Correctness Blockers):**
   - Probe hashes (`probe:<sha256-of-head/tail>`) are never represented, persisted, or consumed as verified content SHA-256: collision promotion is now ledger-global (any root), and every identity assertion filters `probe:%` — `exact_duplicate_groups`, `duplicate_summary`, `build_exact_duplicate_relationships`, cluster exact edges, the "SHA-256 pinned" gates, and content-scoped evidence put/reuse. `doctor` reports `probe_hashed_files` as an advisory count only.
   - Selective invalidation now flags files that newly satisfy a stored QuerySpec: `specs.file_matches_query_spec` powers a "source file now satisfies this QuerySpec but is absent from the immutable snapshot" reason (selections and saved rules; cluster runs inherit via their pinned selection).
   - Tests: `tests/test_probe_hash_integrity.py` (5), `tests/test_invalidation_newly_eligible.py` (2).

2. **Track B (Agent Contract):**
   - `src/pfi/agentapi.py` + `src/pfi/schemas/agent-{context,capabilities,explain,error}.v1.json` (registered in `contracts.py`).
   - Commands: `pfi context --case ID [--intent] [--cursor] [--max-bytes]`, `pfi capabilities [--intent]`, `pfi explain CODE`. Compact canonical single-line JSON; the byte ceiling is enforced on the serialized output including the trailing newline; stable cursors; `next_actions` computed from actual case state and never advertising unsupported operations (a test asserts every advertised command exists in the parser).
   - Stable error taxonomy (`PFIError`, 18 codes) with safe messages and recovery commands; coded errors print `{"ok":false,"error_code":...,"recovery":...}` to stderr, exit 2. Uninitialized ledger → `PFI_NOT_INITIALIZED`.
   - Tests: `tests/test_agent_contract.py` (10).

3. **Track C (Task Façade Vertical Slice — nested exact-duplicate organization):**
   - `src/pfi/tasks.py` + CLI verbs: `start`, `inspect`, `find --duplicates [--subtree]`, `enrich` (honest `PFI_UNSUPPORTED_OPERATION` stub), `organize` (always shadow; `--effect trash|move`, `--destination` inside or outside the root, `--structure preserve|flatten`), `review` (live preflight + exact plan hash), `apply --approved-plan HASH --actor` (hash check → live preflight → capability mint via the existing mechanism → journaled apply), `verify [--deep]`, `undo --approve`, `resume`. Every artifact is linked to the case; agents carry only `--case`.
   - Keeper policy: fewest relative-path segments, then lexicographic. Identity upgrade only for NULL-hash and probe-colliding candidates; lone probes stay excluded from duplicate claims.
   - Engine extensions (additive, previously-valid contracts unchanged): `destination_mode` preserve/flatten + `structure_base`, `collision_policy: suffix` (deterministic `name (2).ext`, never overwrite), absolute out-of-root move destinations with EXDEV verified-copy fallback, and a compile fix when a selection contains both members of a compound unit.
   - Tests: `tests/test_task_facade.py` (18, subprocess-driven) plus a manual full lifecycle verified through `bin/pfi` (apply → verify → byte-identical undo → doctor ok).

4. **Track D (Canonical Skill):**
   - `skills/pfi/SKILL.md` is the one operational protocol (session start via `pfi context`, boundaries, owner-approval rules, bounded context discipline, no source inspection during ordinary use).
   - The five legacy skills are short deprecation redirects (references kept for low-level debugging); `scripts/install_skills.py` installs all six; README/CLAUDE.md updated. Tests: `tests/test_skills_contract.py` (3).

5. **Track E (Black-Box Harness — replaces the self-scored simulation):**
   - `scripts/pfi_blackbox_harness.py`: subprocess-only (imports no `pfi` — statically enforced by test), `SimulatedOwner` sees only actor-visible payloads, `ScriptedCLIActor` discovers each step from PFI's own `next_actions`, telemetry records every command (exit code, stdout/stderr bytes, parsed `error_code`, elapsed), `token_usage` is `null` unless a real runtime supplies it.
   - Eight scenarios: direct directory (with symlink + iCloud placeholder guards), subtree isolation, preserve structure, flatten collisions, RAW/Live-Photo companions, permission failure (coded refusal, zero mutation), source changed after compile (`PFI_SOURCE_CHANGED`, zero mutation), and cold resume (fresh second actor continues from the case id alone).
   - `scripts/run_agent_trial.py` writes telemetry JSON under `.generated/agent_trials/`. The old `scripts/simulate_agent_session.py` and `tests/test_agent_simulation.py` are deleted — their "100% compliance" was self-authored metadata, not evidence.
   - Tests: `tests/test_blackbox_harness.py` (11).
   - The harness actor found and fixed two real contract bugs: context's `find` next_action lacked `--duplicates` (not executable as printed), and `plan_compiled` offered no path to `apply` (state-machine dead end).

## 2. Known Gaps (Deferred)

- `enrich` façade is an honest unsupported stub; enrichment remains low-level.
- `find` requires exactly one admitted case root (multi-root duplicate organization out of slice scope).
- No real model-actor trials yet (Terra Medium, token telemetry, five-skill vs one-skill A/B): harness and external-actor protocol are ready; no actor has run.
- Cross-volume move untested on this host (single volume); engine EXDEV verified-copy path exists and quarantine EXDEV tests cover `_copy_verified`.
- `ready_for_review` context state is not derived (no persisted preflight marker; `plan_compiled` covers it).
- Undo restores files but may leave empty destination directories behind.
- Package protection refuses at organize compile (`PFI_PACKAGE_PROTECTED`), which is earlier than review/apply but on the same coded surface.
