# Active M10 Owner Pilot and Bounded Chunk Retrieval Plan

**Status:** Active — public foundation complete; await the owner-selected pilot root

**Updated:** September 3, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Prove that a small owner-controlled document copy can be retrieved,
reviewed, moved, and restored without conversational reconstruction, swapping,
or a new authority. The public chunk-retrieval foundation is complete; the
private pilot remains deliberately unrun.

This is the only active checklist. The implemented authority remains
[`../ARCHITECTURE.md`](../ARCHITECTURE.md); M12 remains a later read-only MCP
implementation sequence, not current work.

## Implemented public foundation

- [x] Schema v16 persists immutable `embedding.text.segment` vectors with an
  occurrence-bound parent artifact, source/file and upstream-evidence
  provenance, immutable rows, and exact-content rematerialization.
- [x] The cached Python/MPS BGE Small contract has a separate pinned segment
  release. It uses the frozen document prompt, tokenizer, pooling,
  normalization, and dimensions; no Core ML selection changes.
- [x] Segment generation has no raw-text duplicate store: source evidence stays
  authoritative, while rows carry only ordinal, character range, source kind,
  SHA-256, token count, and vector. It refuses truncation, more than 64
  segments per file, or more than 1,000 vectors per job.
- [x] `vector-search --kind embedding.text.segment` returns a bounded best
  segment locator per file and saves only immutable file selections. The
  retrieval manifest can pin this evidence kind and still grade file results.
- [x] Public fixtures cover migration, immutability, source provenance,
  content reuse, cap refusal without segment persistence, no-text result
  payloads, ranking, selection, and hash-pinned evaluation.

## Owner-only pilot gate

- [ ] Receive one exact `PILOT_ROOT`: a dedicated copy of 20–50 mixed native
  and scanned documents, no larger than 50 MiB. Do not substitute a home,
  Desktop, production archive, or a broad folder.
- [ ] Put state, backup, root-relative six-query manifest, OCR review notes,
  relevance judgments, and aggregate report outside Git. Use `local_only`, a
  verified ledger backup, and the interactive profile.
- [ ] Run the resumable baseline; stop on partial/stale catalog state. Run the
  native and OCR segment workflows sequentially with one resident BGE worker;
  stop immediately on swap growth, thermal/performance warning, unsafe memory,
  truncation, failed item, or responsiveness loss.
- [ ] Manually verify each OCR output that drives a top-three result or the one
  proposed move. Import the six root-relative, hash-pinned query judgments and
  require a useful top-three document for every query or a privately recorded
  owner cause.
- [ ] Inspect bounded summaries and segment locators, shadow-compile one
  single-file move, and pause for explicit approval. Only then create a
  15-minute, one-item, exact-byte capability, apply, verify recovery state,
  and undo the unchanged result.

Acceptance: all six queries have a useful top-three result or an owner-recorded
miss; decision-driving OCR is manually accepted; no resource stop occurs; and
the approved file is restored exactly. This opens neither physical page
identity/page vision, visual retrieval, sensitive-media work, nor MCP/UI.

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src examples/providers providers scripts
bin/pfi --help
swift build --package-path providers/apple-vision-ocr
swift build --package-path providers/apple-sensitive-content
git diff --check
git status --short
```
