# Roadmap and Current Limits

PFI turns repeated agent perception into durable, versioned local evidence. Every phase must improve usefulness without sacrificing responsiveness, reproducibility, privacy, resumability, or the existing mutation boundary.

## Milestone codes

The changelog, evaluation reports, and some test names refer to internal milestone codes. They are development phases, not product versions:

| Code | Meaning |
|---|---|
| M8 | Headless release candidate: scan generations, resumable `index`, strict provider contracts, atomic evidence, resource governor, persistent workers |
| M9 | Text-retrieval qualification: offline BGE Small / EmbeddingGemma comparison, Core ML runtime decision |
| M10 | Document workflows: extraction, local OCR, segment (chunk) retrieval |
| M11 | Visual intelligence: perceptual-hash candidates, SigLIP2 scaffold, agent-guided clustering |
| M12-M14 | Pilot hardening, read-only MCP adapter, task-oriented case-driven CLI surface and black-box harness |
| M15 | Semantic organization on the task surface (planned, below) |
| RM-n | Remediation tracks: nested roots, co-movement, native Trash, APFS cloning, probe hashing |

## Implemented

- Referenced-root indexing with scan generations, nested-root protection, and resumable runs.
- Evidence ledger, versioned providers/workflows, persistent JSONL workers, resource-bounded admission.
- Lexical (FTS5) and vector search, document segment retrieval, cluster runs with agent interpretation.
- Selection -> proposal -> preflight -> single-use capability -> journaled execution -> verified undo.
- Task-oriented, case-driven agent surface (`start`, `inspect`, `find`, `organize`, `review`, `apply`, `verify`, `undo`, `resume`) with bounded `context`/`capabilities`/`explain`.
- Read-only MCP adapter (`bin/pfi-mcp`).

## Next: semantic organization on the task surface

- `pfi enrich --case`: coverage-driven orchestration of bundled workflows, resumable and bounded.
- `pfi organize --strategy semantic`: cluster-backed groups that the owner confirms before a shadow plan is compiled.
- Date-bucket organization (`--strategy date`, year/month templates resolved into the plan hash).
- Multi-root cases, façade-level exclusions, and large-root admission.
- Agent-agnostic handoff: one actor advances a case, a different one continues from `pfi context` alone.

## Deliberately deferred

- A native or menu-bar review client; managed-vault (content-addressed import) mode.
- Approximate-nearest-neighbor or persistent pHash indexes until corpus size justifies them.
- Video, page-level vision, and calibrated sensitive-media classification.

## Limits

- macOS-first: Apple Vision OCR, APFS clonefile, and native Trash are macOS-only; the Python core is portable but only exercised on macOS.
- There is no raw delete, overwrite mode, autonomous purge, cross-volume move, whole-disk scan, direct cloud provider, or UI.
- Vector search is brute-force over SQLite; it targets personal-scale corpora.
- Model-backed features need optional dependencies and lazily downloaded weights; the core and test suite do not.

## Engineering gates (all phases)

- One canonical SQLite ledger; providers and clients never write it directly.
- Cheap reconciliation first; hash and enrich only new, changed, stale, or missing content.
- Bounded item/byte queues, short atomic commits, backpressure, and resumability.
- Summary/facet/cursor inspection before raw content expansion, to conserve agent context.
- No general DAG engine, custom vector service, unattended whole-Mac indexing, or permanent purge.
