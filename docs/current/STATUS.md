# Active M12 Owner Pilot Status

**Updated:** September 9, 2026
**Branch:** `develop` (mirrored to `main` via fast-forward)
**Active Head:** Commit `e47dfa6` | Schema Migration: `v23`
**Test Suite:** 218/218 passing in host environment (`PYTHONPATH=src pytest`)
**Integration Runner:** `python3 scripts/run_owner_pilot.py` (9/9 stages passing in 0.05s)

---

## 1. Current Operational Cursor

The Tactical Remediation Track (RM-1 through RM-8) is fully implemented, verified, and merged into both `develop` and `main`:

1. **RM-1 (Nested Root Protection):** Permanent elimination of nested root indexing collisions (`src/pfi/scanner.py`, `src/pfi/db.py`). Overlapping paths are rejected at registration or cataloged under their existing canonical parent.
2. **RM-2 (Compound File Co-Movement):** Enforced atomic movement of sidecar companions (`.xmp`), Live Photo assets (`.heic`/`.mov`), and RAW+JPEG pairs. Moving a primary asset automatically identifies, locks, and co-moves companion files.
3. **RM-3 (Native macOS Trash Recycling):** Organization proposals support `--effect trash`, routing deleted files safely to native macOS Trash (`~/.Trash`). Operations record full SHA-256 hashes and support 100% byte-for-byte reversible rollback via `undo_transaction`. Raw `rm -rf` deletions remain strictly prohibited.
4. **RM-4 (APFS Copy-on-Write & Disk Preflight):** Duplicate resolution and staging leverage instant zero-byte APFS cloning (`clonefile`). Preflight checks verify destination free space buffers and guard application package boundaries (`.app`).
5. **RM-5 (Hierarchical Directory Tree & Zoom):** Schema v23 `directories` table caches file and byte rollups. `bin/pfi tree` provides bounded, depth-controlled progressive semantic zoom without dumping flat file lists.
6. **RM-6 (Two-Tier Fast Hashing & .pfiignore):** Scanning bottlenecks are eliminated via fast probe hashing (first/last 64 KB) paired with `.pfiignore` filtering for transient files (`.DS_Store`, `node_modules`, `*.download`).
7. **RM-7 (Agent Query Micro-DSL):** Token-saving concise query syntax (`ext:pdf,docx size:>10M path:Downloads/* evidence:ocr`) with compact tabular outputs (`--format compact-table`), saving ~60% LLM tokens compared to raw JSON envelopes.
8. **RM-8 (Owner Pilot Acceptance Harness):** Automated 9-stage verification harness (`scripts/run_owner_pilot.py`) asserting zero catalog drift, atomic capability enforcement, and clean transaction undo.

---

## 2. Implemented Architecture & Authority Map

- **Canonical Invariants:** [`NORTH_STAR.md`](NORTH_STAR.md) (immutable ledger truth, no unreviewed mutation, strict evidence graph).
- **Architecture Baseline:** [`../ARCHITECTURE.md`](../ARCHITECTURE.md) (Schema v23 specification, package isolation, directory rollups).
- **Active Plan:** [`PLAN.md`](PLAN.md) (Milestone 12: Real-World Owner Pilot on uncurated local datasets).
- **Transaction Safety & Recovery:** [`../TRANSACTIONS.md`](../TRANSACTIONS.md) (preflight, capability minting, APFS clone, trash, and undo).
- **Agent Skill Interfaces:** Installed at `~/.gemini/antigravity/skills/`, `~/.codex/skills/`, and `~/.claude/skills/`:
  - `pfi-index-files`: Two-tier probe hashing, ignore rules, root registration.
  - `pfi-search-files`: Micro-DSL queries, progressive tree zoom, immutable selection snapshots.
  - `pfi-enrich-files`: Offline BGE Small text embeddings, Apple Vision local OCR, deterministic pHash/dHash.
  - `pfi-cluster-files`: Exact duplicate components, late-fusion clustering, agent interpretations.
  - `pfi-organize-files`: Shadow proposals, preflight checks, capability-bound APFS copy/move/trash execution, and undo.

---

## 3. Historical Milestones & Qualification Archive

Detailed records of historical evaluations and design RFCs are preserved in dedicated archives:
- **M1–M8 Streaming Hardening:** [`../archive/M8_EXECUTION_HARDENING.md`](../archive/M8_EXECUTION_HARDENING.md)
- **M9 Text Embedding & BGE Small Selection:** [`../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md)
- **M9 Core ML Runtime Evaluation:** [`../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md`](../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md)
- **M10 Document Workflow & OCR Trials:** [`../evaluations/M10_DOCUMENT_WORKFLOW_2026-09-03.md`](../evaluations/M10_DOCUMENT_WORKFLOW_2026-09-03.md)
- **M11 Agent-Guided Clustering:** [`../archive/M11_PLAN.md`](../archive/M11_PLAN.md)
- **M12 Surface Architecture Decision:** [`../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`](../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md)

---

## 4. Operational Boundaries & Rules

1. **Headless Execution:** PFI is driven directly by agents via `./bin/pfi` and installed skills. SQLite remains the single source of truth.
2. **Two-Phase Mutation Authority:** Proposals are compiled in shadow mode first (`--shadow`), inspected via `proposal-show` and `proposal-preflight`, and executed only with an expiring capability bound to the exact plan hash.
3. **Zero Raw Deletions:** Deletions are executed only as `trash` movements to native macOS Trash (`~/.Trash`). Any transaction can be reversed with exact SHA-256 fidelity.
4. **Environment Invariant:** Python 3.13.2 executed directly in the host environment (no virtualenv).

---

## 5. Active Plan Tracks (Milestones 12 & 13)

- **Track 12A:** Pilot Runner Enhancement (`--target <path>` & adversarial edge cases in `scripts/run_owner_pilot.py`).
- **Track 12B:** Real-World Owner Pilot on uncurated local directory (`~/Downloads`).
- **Track 12C:** Agent-Simulation & Actor-Critic Evaluation Harness (`scripts/simulate_agent_session.py`).
- **Track 13:** Read-Only Model Context Protocol (MCP) Server Adapter (`pfi_tree`, `pfi_query`, `pfi_roots`).
