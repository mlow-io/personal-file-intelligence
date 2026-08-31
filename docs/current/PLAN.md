# Active M9 Phase 2 Plan

**Status:** Complete

**Updated:** August 31, 2026

**Branch:** `m9-private-corpus-qualification`

**Goal:** Qualify the pinned BGE Small and EmbeddingGemma releases on one owner-designated private text corpus while proving that PFI reuses durable evidence, remains responsive, and exposes bounded agent context without leaking private corpus details into Git.

This is the repository's only active implementation checklist. Phase 1 is preserved by Git commit `4bac69e` and [`../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md). [`../ARCHITECTURE.md`](../ARCHITECTURE.md) remains the implemented technical authority.

## Scope and invariants

- Index only one exact directory explicitly approved by the owner. Never substitute iCloud Drive, the home directory, or another broader ancestor.
- Begin at Gate 0: at most 12 locally materialized, text-rich, non-duplicate documents, eight owner-authored queries, and 50 MiB of candidate source bytes.
- Exclude image-only/OCR-heavy documents from the embedding comparison; they belong to M10 document understanding.
- Keep manifests, relative paths, query text, relevance judgments, private embeddings, ledgers, and raw reports outside Git.
- Use only cached BGE Small revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` and EmbeddingGemma revision `64614b0b8b64f0c6c1e52b07e4e9a4e8fe4d2da2`, fully offline.
- Run one model at a time: BGE under `interactive`, EmbeddingGemma under `balanced`. No overnight profile, concurrent model jobs, downloads, cloud calls, or microbatch experiment.
- Providers never open SQLite. Every expensive item commits atomically; interruptions retain prior progress and workers unload in `finally` paths.
- Evaluation must rank only current vectors matching the exact candidate hash and pinned provider/model release.
- Stop on resource admission pause, new swap pressure, visible responsiveness loss, thermal concern, unexpected provider failure, or stale candidate identity.
- Stop after Gate 0 plus a recorded expand/hold decision. Do not begin Core ML, OCR/VLM, visual intelligence, organization, MCP, SwiftUI, or product-surface work.

## P1 — Pre-private correctness hardening

- [x] Persist the full candidate `file_id → SHA-256` snapshot in every imported retrieval item
- [x] Refuse evaluation when any candidate is missing, inactive, changed, or no longer matches the immutable snapshot
- [x] Rank only vector artifacts matching current content, exact provider release/configuration, model revision, and declared candidate set
- [x] Close job and evaluation persistent workers on success, pause, exception, or interruption
- [x] Add bounded manifest limits and refuse non-finite relevance grades before creating work
- [x] Add regression tests for stale vectors, same-model/different-provider releases, changed relevant/non-relevant candidates, and worker cleanup
- [x] Force private state/SQLite/report artifacts to owner-only permissions and keep manifests outside both Git and the corpus
- [x] Reject exact duplicate/non-text candidates and bind built-in extraction to the source SHA-256 actually read
- [x] Persist redacted baseline handles, frozen snapshot hashes, per-family outcomes, vector/resource measurements, and actionable bounded-summary handles

Acceptance: no private metric can be produced from stale input, a historical vector, a different preprocessing release, or source bytes that differ from the catalog hash; private state is owner-only and all focused and full tests pass.

## P2 — Owner corpus and judgment freeze

- [x] Record the exact approved root without committing it
- [x] Select no more than 12 locally materialized candidate documents totaling at most 50 MiB
- [x] Remove exact duplicate content and exclude formats whose useful text requires OCR
- [x] Author eight retrieval questions before seeing either model's results
- [x] Give each query one to three relevant candidates with grades `3 = exact`, `2 = strong`, `1 = partial`
- [x] Cover known-item, paraphrase, topical, context/date wording, and similar-but-wrong distractor cases
- [x] Import the root-relative manifest and verify its immutable candidate snapshot

Acceptance: candidate membership, hashes, query count, grades, and byte total are frozen before either model is evaluated; nothing private is staged by Git.

## P3 — Conservative comparison and reuse proof

- [x] Reconcile/index the exact root and record run/stage handles, counts, bytes, partial/refusal state, and diagnostics
- [x] Enrich only the manifest candidates with BGE, then EmbeddingGemma, one worker at a time
- [x] Verify complete release-specific vector coverage before query evaluation
- [x] Measure Recall@1/3/5, MRR, nDCG@3/5, per-family outcomes, query latency, inference throughput, peak RSS, truncation, vector storage, failures, and privacy
- [x] Review each candidate's top five results without allowing one aggregate score to auto-select a winner
- [x] Start a fresh CLI process and prove zero new document embedding work on unchanged input
- [x] Record bounded summary bytes/rows and targeted drill-down needed for the agent to understand the corpus

Decision rule: retain BGE unless Gemma improves nDCG@3 by at least `0.05` and wins a material share of owner top-five reviews without violating resource gates. Record “insufficient evidence” when the corpus is too small or outcomes are mixed.

## P4 — Gate decision and closure

- [x] Produce a redacted versioned decision record containing no private paths, query text, item-level judgments, hashes, embeddings, or ledger content
- [x] Decide `expand`, `hold`, or `stop`; expansion may proceed only to 30–50 documents, 12–15 queries, and 150 MiB
- [x] Update STATUS, ROADMAP, DECISIONS only if an invariant changes, and CHANGELOG
- [x] Pass the full test suite, source compilation, contract fixtures, four skill validations, both Swift builds, fresh-ledger doctor, and `git diff --check`
- [x] Finish with focused commits and a clean branch

## Explicit deferrals

- Gate 1 or larger private-corpus work unless Gate 0 passes
- Core ML conversion or MLX/Core ML parity work
- OCR-heavy PDFs, Pages-specific extraction changes, and document VLMs
- Visual embeddings, sensitive-media calibration, and video
- Organization pilots, MCP, SwiftUI, menu-bar UI, managed-vault mode, and distributed services

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src examples/providers providers scripts
for skill_dir in skills/*; do
  python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py "$skill_dir"
done
swift build --package-path providers/apple-vision-ocr
swift build --package-path providers/apple-sensitive-content
git diff --check
git status --short
```
