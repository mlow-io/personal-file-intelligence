# Active M12 Owner Pilot & Surface Execution Plan

**Status:** Active — Tactical Remediation (RM-1..RM-8) complete; Schema v23 active.
**Updated:** September 9, 2026
**Branch:** `develop` (mirrored to `main`)

## Objective
Execute bounded real-world owner pilot trials on uncurated local directories (e.g., `~/Downloads`), harden the pilot harness against adversarial filesystem edge cases, validate agent behavioral compliance via simulation, and implement the approved read-only Model Context Protocol (MCP) server adapter.

## Completed Milestones (Archived)
- **M1–M8:** Headless streaming pipeline, schema v16, receipts, and crash recovery (`docs/archive/M8_EXECUTION_HARDENING.md`).
- **M9–M11:** Private embeddings (BGE Small), offline qualification, and agent-guided clustering (`docs/archive/M11_PLAN.md`).
- **RM-1–RM-8:** Nested root detection, companion co-movement (.xmp/.mov), native macOS Trash (`trash` action), APFS `clonefile`, hierarchical directory rollups (`pfi tree`), probe hashing & `.pfiignore`, query micro-DSL (`pfi query`), and end-to-end pilot verification harness (`scripts/run_owner_pilot.py`).

---

## Active Execution Tracks

### Track 12A: Pilot Runner Enhancement & Adversarial Hardening
- [x] **CLI Target Option:** Add `--target <path>` and `--shadow` flags to `scripts/run_owner_pilot.py` to enable live folder audits in read-only mode without mocking.
- [x] **Adversarial Filesystem Suite:** Expand synthetic fixtures with challenging edge cases:
  - Unicode characters, emojis, trailing whitespace, and complex naming patterns (`Report (1) copy - 2.pdf`).
  - Zero-byte files, broken symlinks, deeply nested directory trees (>15 levels), and permission-denied entries.
- [x] **Gatekeeper Integrity:** Preserve the default synthetic 9-step regression run at <= 0.10s (passing in 0.051s).

### Track 12B: Real-World Owner Pilot on Uncurated Data (`~/Downloads`)
- [x] **Stage 1 (Discovery):** Register target root with fast-probe hashing; verify `.pfiignore` prunes transient items (`*.download`, `*.crdownload`, `.DS_Store`).
- [x] **Stage 2 (Tree Rollup):** Run `bin/pfi tree [root] --depth 2` to inspect space consumers and format distribution without dumping flat file lists.
- [x] **Stage 3 (Micro-DSL Query):** Use `bin/pfi query "name:*(*)*,*-1*,*copy*" --format compact-table` to isolate redundant candidate copies.
- [x] **Stage 4 (Shadow Proposal):** Compile deduplication plan with `--shadow`, confirming APFS zero-byte cloning for staging and companion co-movement (`.xmp` sidecars).
- [x] **Stage 5 (Preflight & Capability):** Run `proposal-preflight`, review plan hash with owner, mint single-use capability, and apply with `--effect trash`.
- [x] **Stage 6 (Undo Trial):** Verify files arrived safely in `~/.Trash`, then run `transaction-undo` on a sample item to prove 100% byte-for-byte SHA-256 restoration.

### Track 12C: Agent-Simulation & Actor-Critic Evaluation Harness
- [x] **Simulation Runner:** Build `scripts/simulate_agent_session.py` (or Antigravity subagent simulation harness).
- [x] **Owner Persona:** Implement a skeptical owner prompt (worried about losing files, asks about disk savings, refuses to approve without a verified plan hash, and tests undo).
- [x] **Compliance Scorecard:** Automatically assert:
  - Token efficiency (used `pfi tree` / `pfi query` instead of dumping flat file lists).
  - Protocol safety (compiled with `--shadow`, minted plan-hash capability token, routed deletions to macOS Trash, zero raw `rm -rf`).

### Track 13: Read-Only Model Context Protocol (MCP) Adapter
- [x] **MCP Server Foundation:** Implement lightweight, read-only MCP server over existing CLI inspection logic (per `docs/evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`).
- [x] **Exposed Tools:** Expose `pfi_tree`, `pfi_query`, `pfi_summary`, and `pfi_roots`.
- [x] **Strict Isolation:** Exclude all write, capability, and mutation paths from the MCP surface.
- [x] **Client Integration:** Validate with Claude Desktop, Cursor, or Antigravity MCP client configuration (`bin/pfi-mcp`, `tests/test_mcp_server.py`).
