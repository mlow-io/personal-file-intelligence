# Active M10 Owner Pilot and Bounded Chunk Retrieval Plan

**Status:** Active — public foundation complete; public-source pilots stopped
at explicit native-input and OCR-policy gates

**Updated:** September 3, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Prove that a small owner-controlled document copy can be retrieved,
reviewed, moved, and restored without conversational reconstruction, swapping,
or a new authority. The public chunk-retrieval foundation is complete. The
user-authorized public-source pilots stopped as designed on native-input and
OCR-policy refusals; neither proceeded to retrieval evaluation or mutation.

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

## Pilot-stop result and next gate

A first dedicated 24-file public-source root (about 9.5 MiB) was prepared
outside Git under the user's explicit authorization. Its final `local_only`
interactive baseline was complete, doctor-clean, SHA-256-pinned, and backed
up; swap was zero before and after native work. The native text/segment job
completed 26 of 30 items, then stopped on two documents above the 64-segment
cap and one 492-page PDF above the 100-page extraction cap.

A fresh 24-file short-document public-source root (about 2.9 MiB) then passed
the same baseline and its native text/PDF workflow completed 32/32 items with
zero swap, no resource pause, and no failure. Its eight Vision OCR requests
returned completed text but reported confidence below the pinned 0.70 minimum;
the no-fallback policy correctly made all eight OCR items terminal failures.
This is a successful refusal, not a qualified M10 workflow: retrieval
evaluation, query judgments, proposal, capability, mutation, and undo were not
run. Detailed state and aggregate records remain outside Git.

- [ ] Receive direction for one replacement `PILOT_ROOT`: a dedicated 20–50
  file mixed native and scanned copy under 50 MiB whose native PDFs are at or
  below the 100-page extraction ceiling, extracted text fits within 64
  non-truncated 384-token segments, and images are expected to satisfy the
  pinned 0.70 OCR policy; alternatively explicitly approve a versioned,
  manually reviewed OCR-policy change. Do not substitute a home, Desktop,
  production archive, or broad folder.
- [ ] Put its state, backup, root-relative six-query manifest, OCR review
  notes, relevance judgments, and aggregate report outside Git. Use
  `local_only`, a verified ledger backup, and the interactive profile.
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
