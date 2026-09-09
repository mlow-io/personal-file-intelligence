# Active M12 Owner Pilot & Surface Evolution Status

**Updated:** September 9, 2026
**Branch:** `develop` (mirrored to `main` via fast-forward)
**Active Head:** Commit `develop` | Schema Migration: `v23`
**Test Suite:** 224/224 passing in host environment (`PYTHONPATH=src pytest` in 17.65s)
**Integration Runner:** `python3 scripts/run_owner_pilot.py` (9/9 stages passing in 0.051s)
**Simulation Harness:** `python3 scripts/simulate_agent_session.py` (100% actor-critic compliance in 0.054s)

---

## 1. Current Operational Cursor

Milestone M12 (Tracks 12A, 12B, 12C) and Track 13 (Read-Only MCP Server Adapter) are fully implemented, verified, and passing:

1. **Track 12A (Pilot Runner Enhancement & Adversarial Hardening):**
   - Added `--target <path>` and `--shadow` flags to `scripts/run_owner_pilot.py` enabling real filesystem audits in shadow mode without mutations.
   - Expanded synthetic fixtures in `create_pilot_dataset` with adversarial edge cases: Unicode characters (`Résumé_2026.pdf`, `Données_financières_2025.txt`), emojis (`📸_vacation_emoji.jpg`), trailing whitespace (`trailing_space .txt`), complex duplicates (`Report (1) copy - 2.pdf`), zero-byte files (`zero_byte_sentinel.dat`), broken symlinks (`broken_link.txt`), and deep nesting (>15 levels: `level_16`).
   - Gatekeeper performance maintained: 9-step synthetic suite runs in 0.051s (well under the 0.10s ceiling).

2. **Track 12B (Real-World Owner Pilot on Uncurated Data `~/Downloads`):**
   - **Stage 1 (Discovery):** Registered `~/Downloads` root with `.pfiignore` filtering transient files (`.DS_Store`, `*.download`, `*.crdownload`, and archive batches); completed scan in 0.12s.
   - **Stage 2 (Tree Rollup):** Generated hierarchical tree rollup (`bin/pfi tree --depth 2`) summarizing 47 files (422 MB) without flat file dumping.
   - **Stage 3 (Micro-DSL Query):** Isolated exact duplicates via `bin/pfi query "duplicate:yes" --format compact-table` identifying redundant multi-megabyte image and resume pairs.
   - **Stage 4 (Shadow Proposal):** Compiled `--shadow` organization plan bound to plan hash `1a1d2c2a348a2241273a1ace34071ec959e0c8fbb89622b1a3a9a87526fb48f2`.
   - **Stage 5 (Preflight & Capability):** Ran `proposal-preflight` (ok=true), minted single-use capability token `e1463ef0-7f64-4853-b7a1-d43cedbeb51a`, and executed with `--effect trash` safely recycling duplicate asset via native macOS Foundation `trashItemAtURL`.
   - **Stage 6 (Undo Trial):** Verified file presence in `~/.Trash`, executed `transaction-undo` restoring the file with 100% byte-for-byte SHA-256 match, and verified zero catalog drift with `bin/pfi doctor` (ok=true).

3. **Track 12C (Agent Simulation & Actor-Critic Evaluation Harness):**
   - Built `scripts/simulate_agent_session.py` roleplaying a skeptical owner persona demanding token efficiency, verified plan hashes, and reversible undo.
   - Automated actor-critic evaluator asserted 7/7 criteria (100% compliance score): token efficiency (tree + micro-DSL), shadow safety, no raw `rm`, exact capability binding, native Trash routing, undo reversibility, and ledger integrity. Added regression test `tests/test_agent_simulation.py`.

4. **Track 13 (Read-Only Model Context Protocol Adapter):**
   - Implemented `src/pfi/mcp_server.py` and executable wrapper `bin/pfi-mcp` per `docs/evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`.
   - Exposed 4 strictly read-only inspection tools: `pfi_roots`, `pfi_tree`, `pfi_query`, and `pfi_summary`.
   - Verified strict isolation from write/capability paths with 5/5 unit tests in `tests/test_mcp_server.py`.
