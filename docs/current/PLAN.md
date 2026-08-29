# Active M9 Phase 1 Plan

**Status:** Complete

**Updated:** August 29, 2026

**Branch:** `m9-text-embedding-qualification`

**Goal:** Qualify the already-cached BGE Small EN v1.5 and EmbeddingGemma 300M text-embedding models through PFI's existing provider, workflow, job, artifact, vector, resource, evaluation, and summary contracts.

This is the repository's only active implementation checklist. The completed release-candidate plan is closed in [`../archive/M8_RELEASE_CANDIDATE_PLAN.md`](../archive/M8_RELEASE_CANDIDATE_PLAN.md) and proven by [`ACCEPTANCE.md`](ACCEPTANCE.md). [`../ARCHITECTURE.md`](../ARCHITECTURE.md) remains the implemented technical authority.

## Scope and invariants

- Use only the cached BGE Small revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` and EmbeddingGemma revision `64614b0b8b64f0c6c1e52b07e4e9a4e8fe4d2da2`.
- Force offline model resolution; do not download, call cloud services, or process arbitrary personal folders.
- Providers never open SQLite. Inference stays outside transactions and results enter through the engine-owned atomic completion path.
- Keep one local model worker resident at a time. Obey interactive/balanced admission, batch, input, declared-memory, thermal, and low-power limits.
- Establish tokenizer, task-prefix, truncation, pooling, normalization, dtype, and dimensions as a versioned reference contract before Core ML work.
- Use repository fixtures for committed evaluation. A private corpus may later be imported only through a path-free manifest template and must remain uncommitted.
- Stop after the Phase 1 comparison report. Do not begin Core ML export, visual intelligence, MCP, SwiftUI, Rote integration, or organization-product work.

## P1 — Planning authority

- [x] Close the completed release-candidate plan and retain its evidence in the archive, acceptance record, changelog, and Git history
- [x] Replace the stale roadmap with the current M9–M12 sequence and conservative gates
- [x] Correct stale dates, duplicated authority links, and model-download contradictions
- [x] Establish this single active M9 Phase 1 checklist

## P2 — Offline persistent providers

- [x] Add one generic framed-JSONL text-embedding worker with offline-only model loading
- [x] Pin BGE Small and EmbeddingGemma provider releases, workflows, policies, revisions, and resource declarations
- [x] Make document and query preprocessing explicit: prefix/prompt, tokenizer revision, maximum tokens, truncation, pooling, normalization, dtype, and dimensions
- [x] Persist model-load, per-item inference, input-token, output-dimension, vector-byte, throughput, and observed-memory measurements
- [x] Prove one model load across several durable job items, clean unload, restart/resume, malformed-input refusal, and no provider SQLite access

Acceptance:

- Each provider produces finite L2-normalized vectors of its pinned dimension entirely offline.
- Repeated inputs are deterministic or have cosine similarity at least `0.999999` and maximum absolute difference at most `1e-5` on this host.
- Interactive and balanced runs retain committed progress and never admit work above declared resource ceilings.

## P3 — Repository-safe evaluation lane

- [x] Add a small generated/document fixture with explicit retrieval queries and graded relevance
- [x] Add a path-free private-corpus manifest template and importer that resolves owner-supplied relative paths only at runtime
- [x] Index fixture documents through ordinary baseline, extraction, workflow jobs, immutable artifacts, and vectors
- [x] Rank queries against the persisted release-specific vectors and persist Recall@k, MRR, nDCG, latency, throughput, storage, memory, failures, and privacy measurements
- [x] Demonstrate durable resume, unchanged-work reuse, content-level evidence reuse, and bounded summary output
- [x] Keep private content, absolute private paths, private embeddings, and sensitive judgments out of Git

Acceptance:

- The fixture can be recreated from repository text and a fresh schema-v15 ledger.
- A second unchanged enrichment request creates no model work and preserves the same current vector evidence.
- Evaluation uses release-pinned artifacts from the canonical ledger rather than an ad hoc vector store.
- BGE Base is not introduced unless BGE Small materially fails and the failure is recorded.

## P4 — Comparison and closure

- [x] Run both candidates under conservative interactive and balanced profiles
- [x] Produce a versioned comparison report containing commands, revisions, configurations, hardware, task metrics, latency, throughput, vector storage, peak memory, failures, reuse, and limitations
- [x] Record a provisional reference provider or explicitly state that evidence is insufficient
- [x] Update STATUS, ROADMAP, ARCHITECTURE where implementation changed, DECISIONS only for consequential invariants, and CHANGELOG
- [x] Pass the full test suite, source compilation, 18 contract fixtures, four skill validations, fresh-ledger doctor, and `git diff --check`
- [x] Finish with focused commits and a clean branch

## Explicit deferrals

- Private-corpus qualification beyond the safe import template
- Core ML conversion and MLX/Core ML parity benchmarking
- BGE Base unless the recorded escalation condition is met
- Visual embeddings, sensitive-media calibration, and VLMs
- Whole-folder organization pilots and product surfaces
- MCP, SwiftUI, menu-bar UI, managed-vault mode, and distributed services

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src examples/providers providers scripts
for skill_dir in skills/*; do
  python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py "$skill_dir"
done
git diff --check
git status --short
```
