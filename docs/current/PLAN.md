# Active M10 Owner Pilot and Bounded Chunk Retrieval Plan

**Status:** Active — local document/OCR qualification is stopped; public-first
cloud semantic-evidence qualification is prepared but has made no network call

**Updated:** September 5, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Preserve local chunk retrieval while qualifying, on frozen public
text only, whether tightly bounded cloud JSON can add grounded semantic
evidence for later review. This does not reopen the stopped OCR gate or an
owner organization pilot.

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
- [x] Three disabled-by-default direct cloud JSON candidates have immutable
  manifests/releases, exact prompt SHA-256, model identity, price book,
  taxonomy, context/output ceilings, and no credential in Git. They cannot run
  unless explicitly armed and invoked with cloud-text opt-in.
- [x] The engine sends only a maximum of six current source BGE segments within
  16 KiB, validates citations/schema/taxonomy on return, records normalized
  evidence and measurements only, and never gives a cloud provider SQLite,
  source-path, image, tool, or organization access.
- [x] Apple Vision now accepts scan-only PDFs through a bounded local PDFKit
  route: at most 100 pages, 16 million pixels per rendered page, 2 million OCR
  characters, one private temporary page render at a time, and returned
  page-to-character locators. The public fixture proves the ordinary
  source-bound OCR and hash-pinned evaluation contracts without selecting OCR
  quality.
- [x] A separate local Tesseract/Poppler scanned-PDF provider uses the same
  page, pixel, character, timeout, source-bound, and zero-upload boundaries.
  It is registered as an evaluation-only baseline, not a selected OCR route.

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
run. Detailed state and aggregate records remain outside Git. The route now
handles scan-only PDFs, but this does not retroactively qualify Vision accuracy
or alter that confidence refusal.

## Public cloud semantic-evidence qualification

- [x] Retain BGE Small source chunks as the sole local semantic-retrieval
  index. On an external frozen 30-document, 12-query non-personal corpus,
  file-collapsed 384-token segments reached useful top-three results on 10/12
  queries (Recall@1 .750, Recall@3 .833, MRR .792), versus 2/12 for
  whole-document vectors. The 30/30 segment workflow emitted 321 rows with
  zero swap, no resource/thermal/responsiveness stop, SHA rescan reuse, fresh
  zero-work reuse, and a clean doctor. Corpus and detailed evidence stay
  outside Git; this is retrieval evidence, never organization authority.
- [x] Cloud summaries are not vectorized or treated as organization authority.
- [x] Add the `semantic.document` workflow, provider boundary, strict grounded
  schema, disabled OpenAI/Gemini/DeepSeek candidates, explicit arming command,
  public manifest template, per-request latency/token/upload/cost recording,
  and sequential benchmark interface. No key, request, owner text, or vendor
  response has been used or retained.
- [ ] Freeze a varied non-personal native-text corpus and reviewed development
  and held-out annotations outside Git. Run local BGE segment retrieval first;
  stop on a failed source/segment prerequisite.
- [ ] With keys supplied later, arm one candidate at a time and run only the
  public corpus through `provider-benchmark --allow-cloud-text` with an
  explicit total ceiling no greater than $3. Compare both pinned prompts on
  development items, then one locked prompt on held-out items.
- [ ] Record only aggregate quality, citation, malformed-output, latency,
  token, upload, and cost results in Git. Select the least-cost candidate that
  meets the predeclared public gate, or retain no default. Do not run owner
  text until this decision and a separate explicit owner opt-in.

## OCR qualification before another owner pilot

- [x] Freeze one generated, non-personal three-page scanned-PDF route fixture
  with its exact transcript and field/layout checks outside Git. It is a
  route/policy smoke fixture, not a selection-quality corpus.
- [x] Run Apple Vision alone under the interactive profile. It returned text
  but its aggregate confidence was 0.567, below the immutable 0.70 floor
  (page range 0.476–0.631), so the sole job item failed closed. Swap stayed at
  zero and macOS reported no thermal or performance warning.
- [x] Stop the comparison at that confidence-policy failure. Tesseract was not
  run, no character-error or field/layout score was accepted, no challenger
  was downloaded, and no OCR route was selected.
- [x] Freeze a compact public, non-personal corpus outside Git with nine PDFs
  and eleven pages spanning clean/degraded scans, multi-column layouts, forms,
  tables, formulas, mixed layouts, and born-digital PDFs. Its exact
  transcripts, field/layout checks, source hashes, ledger, and detailed
  evidence remain external.
- [x] Pin and download only `ibm-granite/granite-docling-258M-mlx` outside
  Git: revision `e9939db25d2f296c8678d0491c4609a8c596c50a`, 15 complete
  artifact hashes (including the 630,696,724-byte weight), Apache-2.0 license,
  isolated MLX 0.29.1/`mlx-vlm` 0.3.3 runtime, DocTags prompt/output contract,
  processor/tokenizer configuration, image settings, and runtime identity. No
  other challenger was downloaded.
- [x] Run Granite through one resident MLX worker under the interactive
  profile. It stopped at 6/9 completed files: the multi-column page returned
  malformed DocTags, then two later items were paused because available memory
  fell below the resident-worker safety budget. The run was not resumed and
  Apple Vision/Tesseract were not run on this corpus.
- [x] Record the bounded stop: completed-item character error rate was 0.579;
  worker peak RSS was 1.50 GiB, below the 3 GiB ceiling; swap stayed zero and
  macOS reported no thermal or performance warning. The incomplete run does
  not support a quality, layout, table, formula, latency, or throughput claim.
- [x] **Reject Granite for this M10 gate.** It is neither selected nor retained
  as a PFI provider/challenger: source, model weights, isolated runtime,
  predictions, ledger, and detailed report remain outside Git. Do not lower
  the existing Vision 0.70 policy, download another challenger, or resume the
  owner/private pilot in this pass.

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
the approved file is restored exactly. Page-to-character locators are now OCR
evidence only; this opens neither page-level visual retrieval, visual
embeddings, sensitive-media work, nor MCP/UI.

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
