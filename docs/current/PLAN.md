# Active M12 Owner Pilot Execution Plan

**Status:** Active — Tactical Remediation (RM-1..RM-8) complete; Schema v23 active.
**Updated:** September 9, 2026
**Branch:** `develop` (mirrored to `main`)

## Objective
Execute bounded, real-world owner pilot trials on uncurated local directories (e.g., `~/Downloads` containing duplicates, copies, and multi-format files). Validate token efficiency, safe discovery, zero-risk shadow proposals, APFS cloning, and 100% reversible native macOS trash operations.

## Completed Milestones (Archived)
- **M1–M8:** Headless streaming pipeline, schema v16, receipts, and crash recovery (`docs/archive/M8_EXECUTION_HARDENING.md`).
- **M9–M11:** Private embeddings (BGE Small), offline qualification, and agent-guided clustering (`docs/archive/M11_PLAN.md`).
- **RM-1–RM-8:** Nested root detection, companion co-movement (.xmp/.mov), native macOS Trash (`trash` action), APFS `clonefile`, hierarchical directory rollups (`pfi tree`), probe hashing & `.pfiignore`, query micro-DSL (`pfi query`), and end-to-end pilot verification harness (`scripts/run_owner_pilot.py`).

## Milestone 12 — Real-World Owner Pilot Checklist

- [ ] **Stage 1: Safe Discovery & Bounded Ingestion**
  - Register target directory (e.g. `~/Downloads` or representative test folder) with fast-probe hashing.
  - Verify `.pfiignore` honors ephemeral/scratch patterns (`*.download`, `*.crdownload`, `.DS_Store`).
  - Run `pfi tree` with depth zoom to inspect space usage and format breakdown without context bloat.

- [ ] **Stage 2: Token-Efficient Retrieval & Selection**
  - Execute Query Micro-DSL searches (e.g., `ext:pdf,png,zip size:>10M`, duplicate name patterns `*(1)*`, `*-1*`, `*copy*`).
  - Generate immutable selection snapshots (`--save-selection`).
  - Validate exact content duplicates via SHA-256 cluster components.

- [ ] **Stage 3: Shadow Proposal Compilation**
  - Formulate non-destructive reorganization and deduplication specs (preferring APFS hardlink/clone or moving redundant copies to native Trash).
  - Run proposal compilation with `--shadow` to verify path mapping and companion co-movement.
  - Run `proposal-preflight` to enforce disk safety, package boundary isolation (`.app`), and capability binding.

- [ ] **Stage 4: Owner Review & Capability-Bound Execution**
  - Present user with exact plan hash, affected items/bytes, and summary.
  - Obtain user explicit approval and generate short-lived capability token.
  - Apply proposal (`apply-proposal`) and verify atomic execution receipt.

- [ ] **Stage 5: Fidelity & Undo Verification**
  - Verify deduplicated/moved files in filesystem and macOS Trash (`~/.Trash`).
  - Execute `transaction-recovery` / `undo` trial on a subset to demonstrate 100% byte-for-byte fidelity restoration.
