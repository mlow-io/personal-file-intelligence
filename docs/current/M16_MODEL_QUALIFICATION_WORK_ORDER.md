# M16 Work Order — Visual & Media Model Qualification Lane

> Drafted 2026-09-20 for execution by an engineering agent (Codex or equivalent).
> Motivation: unlock honest photo event/content organization ("photos by
> event/content" is currently gated — ADR-034). The gap is not features, it is
> qualified models. This lane builds the qualification machinery and runs it.

---

```text
Work order — M16: visual & media model qualification for PFI

PFI is a headless personal file-intelligence kit (Python, src/pfi, run via bin/pfi,
tests: PYTHONPATH=src python3 -m pytest -q). Follow AGENTS.md (and CODEX.md if you
are Codex). Before editing, read:

- docs/current/NORTH_STAR.md, docs/ARCHITECTURE.md, docs/current/PLAN.md (M15 is the
  active plan; this lane is parallel, not a replacement)
- docs/current/DECISIONS.md — especially ADR-018 (evaluation is a separate authority
  domain), ADR-019 (perceptual hashes precede learned visual models), ADR-022
  (sensitive classification requires independent agreement), ADR-032 (cloud lane is
  text-only, disabled by default), ADR-034 (SigLIP2 failed its gate; no silent
  substitution or challenger downloads)
- src/pfi/evaluation.py (eval sets, register_model_release, run_evaluation, metrics)
- src/pfi/sensitive.py (consensus_result), src/pfi/worker.py (PersistentJSONLWorker),
  src/pfi/jobs.py (provider execution + contracts), src/pfi/media.py (dhash/phash),
  src/pfi/evidence.py (artifacts/kinds)
- providers/ (apple-vision-ocr, apple-sensitive-content, coreml-bge-embedding,
  local-models, hf-image-classifier.py, local-pdf-ocr) and config/providers/*.json,
  config/model-lock.json
- scripts/m9_*.py and scripts/m11_bge_qualification.py (qualification script
  patterns: generated NON-PERSONAL corpora, offline pins, recorded verdicts)
- docs/evaluations/ (report style; note the honest SigLIP2 failure record)
- tests/test_evaluation.py, tests/test_siglip2_provider.py

Facts to preserve (invariants — violating any of these fails the work order):

- SQLite is canonical. Providers return validated results and never write the ledger.
- Evaluation truth and predictions stay separate authorities (ADR-018); eval sets and
  completed evidence are immutable.
- Perceptual hashes remain the deterministic baseline signal under any learned model
  (ADR-019): learned models must beat them in qualification, not replace them blindly.
- Sensitive classification requires independent agreement between differently-trained
  models (ADR-022). A single model is never authority, however good its numbers.
- The cloud lane is TEXT-ONLY (ADR-032). Cloud LLMs may receive local evidence TEXT
  (OCR output, labels, confidences, cluster exemplar descriptions). Image BYTES never
  go to the cloud in this change; making that possible would be an explicit owner
  decision plus a new ADR, not something you decide here.
- Any new visual model must pass its own recorded qualification gate before becoming
  a default anywhere (ADR-034 precedent). Failures are recorded honestly — "safe
  resource behavior alone is not semantic utility."
- Qualification corpora are synthetic or public, never the owner's personal files.
- All model work stays resource-bounded (resource profiles, model-lock.json pinning,
  persistent-worker supervision). No unpinned network downloads.

Problem: the owner wants these capabilities, each currently unqualified or missing:

1. pHash/dHash near-duplicate clustering (engine exists; clustering QUALITY unqualified)
2. Image-embedding clustering (no admitted default model)
3. OCR on images — screenshots becoming searchable text evidence (provider targets
   PDFs today; standalone images need extension)
4. Screenshot-vs-everything-else classification via fusion of extension + OCR +
   image signals (does not exist as a workflow)
5. Sensitive-content models: compare several, tune the ADR-022 consensus, add
   fine-grained sub-category separation (owner-defined categories separated via
   score-vector clustering), and make calibration drift agent-checkable
6. A modern CLIP-class image<->text embedding for retrieval and organization
   (SigLIP2 base failed its gate; a successor must beat both the deterministic
   baseline AND SigLIP2's recorded numbers)
7. A fast local vision->labels+confidences tagger producing versioned evidence
8. Cloud-LLM last mile: quick summaries / expectation-alignment over ACCUMULATED
   LOCAL EVIDENCE TEXT ONLY (cheap, non-authoritative, cost-capped)

Phase 0 — inventory and baseline (read-only + benchmark scaffolding only)

1. Produce a capability matrix for items 1-8: exists / needs extension / needs new
   model, each with file:line evidence and the exact gap.
2. Measure today's baselines where possible: pHash clustering quality on a transform
   fixture (resize/crop/re-encode crops of synthetic images); the two existing
   sensitive models singly vs consensus on a synthetic labeled set; existing OCR
   accuracy on a synthetic screenshot fixture.
3. Commit no behavior changes in Phase 0.

Phase 1 — generalize the qualification harness

1. Extend the evaluation.py patterns into one harness with gate types per task:
   - retrieval: recall@k on labeled text<->image or query<->item pairs
   - clustering: ARI/NMI against ground-truth groups on a fixture with known classes
   - OCR: character/word error rate plus term recall on known text
   - classification: per-class precision/recall and calibration (ECE), plus
     consensus agreement matrices for the sensitive lane
2. Synthetic/public fixture generators per task, regenerable and immutable once
   pinned (hash-pinned like existing eval sets). Photo transforms must include
   resize, crop, re-encode, and JPEG artifacts. Sensitive fixtures must be clearly
   labeled public/synthetic sets with documented provenance — zero personal data.
3. Every qualification run: pins the model release (register_model_release +
   model-lock), records config/inputs/time, and writes a docs/evaluations/ report in
   the existing style with a pass/fail verdict against pre-declared thresholds.

Phase 2 — capability qualifications (independent; land in this value order)

2a. Image OCR: extend the apple-vision-ocr path to standalone images; qualify on the
    screenshot fixture; register results as an evidence kind searchable by the
    existing text search (this alone unlocks screenshot search).
2b. Screenshot classifier: deterministic-first fusion (extension heuristics + OCR
    text density + image statistics + optional 2d/2f embeddings) exposed as a
    workflow + provider with measured precision/recall. No single-model monopoly.
2c. Sensitive lane: benchmark at least three differently-trained local models
    (apple-sensitive-content, falconsai-sensitive-vit, plus one pinned HF candidate
    via the existing hf-image-classifier script); tune consensus thresholds
    (ADR-022); add fine-grained sub-category scores and score-vector clustering so
    owner-defined categories separate cleanly (demonstrate on synthetic sets with a
    confusion matrix); category names and thresholds live in config, never code.
2d. Image-text embeddings: select 1-2 modern CLIP-class candidates that run locally
    within resource profiles; run the full ADR-034-style gate (text->image retrieval
    + clustering vs the pHash/deterministic baseline and vs SigLIP2's recorded
    results). Admission as a default requires beating all of those. Failures are
    recorded like the SigLIP2 one.
2e. Fast labeler: a local classifier returning labels + confidences as versioned
    provider-result evidence, with a per-image latency budget that fits the
    interactive resource profile.
2f. Cloud last mile: text-only summarization/categorization suggestions over local
    evidence (OCR text, labels, exemplar descriptions) through the existing disabled
    -by-default cloud lane, hard cost ceiling, outputs marked non-authoritative.

Phase 3 — drift monitoring and agent-verifiable calibration

1. Persist calibration baselines per qualified release (score distributions,
   threshold ROC points, gate subset ids).
2. Add a drift check (CLI, e.g. pfi eval-drift or an extension of the existing eval
   commands) that re-runs stored gate subsets and reports slippage vs baseline with
   a coded verdict — bounded output, no source inspection needed.
3. Surface drift as a warning in agent-facing context so a future agent can check
   whether precalibrated work is slipping, on demand.

Phase 4 — acceptance and reporting

1. Capability matrix with measured numbers (or honest "not qualified — deferred")
   for all eight items.
2. Harness + fixture generators committed; eval sets immutable and regenerable.
3. Every admitted model has a pinned release, a qualification report, and a recorded
   gate pass; every failure is recorded with numbers.
4. Sensitive lane: consensus + owner-defined sub-category separation demonstrated on
   synthetic sets; the drift check runs and reports cleanly.
5. Cloud usage in this change is provably text-only with the cost ceiling enforced.
6. Full suite green; slow qualification gates are opt-in markers so the default
   suite stays fast. STATUS/PLAN/CHANGELOG updated; a new ADR only if an invariant
   actually changes (it should not in this lane).
7. Final report: the matrix with numbers, admitted vs failed models, a drift-check
   demonstration, and explicitly deferred items.

Constraints: small tested adapters over the existing engine; no engine rewrite; no
personal corpora; no unpinned downloads; nothing becomes a default without its gate
pass; keep the default test suite under ~90 seconds.
```
