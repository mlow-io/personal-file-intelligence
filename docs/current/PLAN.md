# Active M10/M11 Bounded Foundations Plan

**Status:** Complete — await the next explicitly authorized gate

**Updated:** September 3, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Turn the public M10 document contract into one complete, recoverable
document workflow, then replace M11's all-pairs pHash gate with a bounded
candidate-generation foundation. Both lanes use only repository-safe fixtures
and disposable state.

M9 is closed at `3273ef7`: the selected embedding contract remains the pinned
Python/MPS BGE Small reference. The Core ML challenger is retained, not
adopted. This is the only active implementation checklist; the implemented
technical authority remains [`../ARCHITECTURE.md`](../ARCHITECTURE.md).

## Shared scope and invariants

- Remain headless and driven through the existing Python engine and JSON CLI.
  Do not add MCP, SwiftUI, a menu-bar client, a second database writer, or a
  provider-owned manifest.
- SQLite remains canonical. Providers return validated evidence through the
  engine; they do not write the ledger or mutate a selected root.
- Do not download, convert, register, or change the selected BGE/Python-MPS
  embedding release. Do not commit generated model assets or access a private
  corpus.
- All acceptance uses checked-in public definitions and materialized
  disposable roots. A real owner archive, Vision quality assessment, page
  retrieval, visual-model qualification, sensitive-media calibration, and
  video remain later gates.
- Preserve immutable selections, exact proposal hashes, live preflight,
  single-use bounded capabilities, journal-before-mutation, and unchanged
  state required for undo. Never add raw delete or overwrite behavior.
- Keep resource and complexity work explicitly bounded. Candidate eligibility
  is not permission for unbounded comparison, memory, or parallelism.

## M10 — Complete public document workflow

- [x] Define public native-text, scanned-image OCR, and long-document fixture
  inputs; prove local provider result validation, source:file provenance, and
  summary-first bounded inspection (`c8faf85`).
- [x] Extend the fixture acceptance from indexed evidence to a deliberately
  scoped immutable selection, typed organization proposal, live preflight,
  single-use approval, journaled move, and undo in a disposable root.
- [x] Prove OCR/native artifacts remain hash-bound and that summaries never
  carry document payloads while the mutation path operates only on selected
  file identities.

Acceptance: one public mixed document root completes native extraction and
local OCR evidence, exposes compact planning handles, then moves only the
reviewed selected receipt through the existing approval gate and restores it
with undo. No transaction occurs before approval and no provider writes the
ledger or filesystem.

## M11 — Bounded perceptual-hash candidate generation

- [x] Build a deterministic pHash/dHash band candidate index over current,
  hash-bound perceptual evidence. It may reduce exact comparisons, but it may
  not decide a relationship.
- [x] Retain exact Hamming checks for both hashes and inferred/unreviewed
  relationship authority. Refuse when the generated candidate-pair cache
  exceeds the caller's explicit comparison budget.
- [x] Add public/disposable tests proving no false-negative candidates at the
  configured Hamming threshold, a sparse set avoids its theoretical all-pairs
  cost, and dense inputs still fail closed at the budget.

Acceptance: candidate generation has a visible deterministic strategy and
bounded candidate count; every emitted relationship passes the existing exact
two-hash threshold and remains inferred/unreviewed. It creates neither a
second vector/index authority nor an unbounded pairwise path.

## Explicit deferrals

- Owner-archive M10 pilot, selected embedding retrieval over pages/chunks, and
  measured Vision OCR quality.
- CLIP/SigLIP retrieval, approximate vector indexing, persistent pHash index
  tables, sensitive-media calibration, video, and page-level vision.
- Reopening the M9 Core ML decision before the separately required complete,
  unchanged owner-only baseline exists.
- MCP, SwiftUI, menu-bar UI, managed-vault mode, or commercial packaging.

## Validation commands

```sh
PYTHONPATH=src python3 -m pytest -q tests/test_m10_document_workflow.py tests/test_media.py tests/test_pipeline.py
PYTHONPATH=src python3 -m pytest -q
python3 -m compileall -q src examples/providers providers scripts
swift build --package-path providers/apple-vision-ocr
swift build --package-path providers/apple-sensitive-content
git diff --check
git status --short
```
