# Active M9 Phase 3 Plan

**Status:** Complete — retain Python/MPS

**Updated:** September 3, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Determine whether a native Swift/Core ML provider can replace the pinned Python/MPS BGE Small reference without changing retrieval semantics, weakening the provider boundary, or exceeding the 16 GB host's responsiveness and memory constraints.

This is the repository's only active implementation checklist. Phase 2 is preserved by Git commit `3c95d76` and [`../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md). [`../ARCHITECTURE.md`](../ARCHITECTURE.md) remains the implemented technical authority.

## Scope and invariants

- Convert only cached BGE Small EN v1.5 revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, whose pinned weight artifact SHA-256 is `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`.
- Preserve the v1 contract: trimmed input with a 100,000-character admission ceiling, lowercasing BERT WordPiece tokenization, CLS/SEP and token-type/attention-mask semantics, 384 finite `float32` values, CLS pooling, L2 normalization, 512-token ceiling, empty document prefix, and query prefix `Represent this sentence for searching relevant passages: `.
- Use only local cached assets. No model download, cloud request, alternate model, private-data export, or unreviewed generated model artifact enters Git.
- Treat conversion as a gated experiment. Python/MPS remains the selected runtime unless Core ML proves semantic parity and an operational benefit.
- Register Core ML as a distinct immutable provider/model release whose identity includes the converted artifact, conversion configuration, toolchain, preprocessing contract, and requested compute policy; never attach native output to the Python/MPS release.
- Keep tokenization and request preparation outside the Core ML graph unless an equally pinned native implementation can prove exact token-ID, attention-mask, special-token, padding, and truncation parity.
- The Swift provider implements the existing bounded persistent JSONL worker protocol. It never opens SQLite, mutates files, invents a second manifest, or changes the ledger contract.
- Run one substantial model and one compute configuration at a time. No cross-runtime concurrency, automatic microbatch tuning, swap growth, or responsiveness loss is acceptable.
- Commit completed evidence through the existing short atomic ledger path; never buffer an unbounded run in worker memory.
- Do not claim Neural Engine, GPU, or CPU execution from a requested Core ML compute policy alone. Record only the policy and measurements the host can actually substantiate.
- Stop after the adopt/retain decision. M10 document work may proceed only in its isolated ownership lane; M11, MCP, SwiftUI, menu-bar, and product-surface work remain deferred.

## P1 — Freeze the parity gate

- [x] Record the local Python, PyTorch, Transformers, tokenizers, coremltools, Swift, Xcode, SDK, macOS, and hardware versions used by the experiment
- [x] Hash and lock `config.json`, `tokenizer.json`, `tokenizer_config.json`, `special_tokens_map.json`, `vocab.txt`, the Python reference runner, and the existing weight artifact
- [x] Correct reference truncation reporting so it distinguishes an input that exactly fills 512 tokens from input that actually lost tokens
- [x] Add a repository-safe fixture covering document and query prefixes, Unicode, punctuation, trimming, the character ceiling, empty/whitespace refusal, special tokens, and 2/64/256/511/512/513-token behavior
- [x] Generate exact reference input IDs, attention masks, token-type IDs, truncation metadata, vectors or stable vector digests, norms, and ranked similarity expectations from the pinned Python provider
- [x] Predeclare per-vector maximum absolute error, RMSE, cosine, norm, and rank-margin thresholds after a float32 conversion probe but before evaluating the Core ML fixture
- [x] Refuse fixture generation when the model revision, any locked asset hash, runtime lock, or preprocessing contract differs

Acceptance: the reference fixture makes input preparation and output semantics independently reproducible without private content or network access. Exact tokenizer arrays must match. Output tolerance is fail-closed and includes finite 384-dimensional float32 output with norm within `1e-4` of 1.0, cosine similarity at least `0.999`, recorded maximum absolute error and RMSE ceilings, and no inversion among fixture pairs whose reference score margin exceeds the frozen epsilon.

## P2 — Prove conversion feasibility

- [x] Record a deterministic conversion recipe, exact source hashes, package versions, input/output names, shapes, dtypes, deployment target, precision, and conversion command
- [x] Create a dedicated pinned conversion environment rather than using either inconsistent global Core ML installation; record the lock and do not change the ordinary Python/MPS runtime
- [x] Prove the converted graph exposes the last hidden state required for external CLS pooling and normalization, or explicitly pin an equivalent in-graph implementation
- [x] Test bounded dynamic sequence shapes; if conversion requires static 512-token inputs, compare against an equivalent fixed-512 Python baseline and record that divergence
- [x] Keep generated `.mlpackage`, `.mlmodel`, and `.mlmodelc` assets outside Git; commit only recipe, hashes, metadata, and validation evidence
- [x] Compare a direct Python invocation of the converted model against the frozen reference before implementing the Swift worker
- [x] Stop and retain Python/MPS if conversion is unsupported, materially changes tokenization/output semantics, or requires an unbounded custom native stack

Acceptance: one locally generated, hash-identified Core ML artifact can reproduce the frozen fixture within the predeclared tolerance using bounded inputs. Conversion feasibility alone does not select Core ML.

## P3 — Native provider and contract validation

- [x] Add one focused Swift package/provider using Core ML behind the existing ready/heartbeat/batch/result/error/shutdown protocol
- [x] Bind the ready frame to provider, model revision, preprocessing/configuration hash, and output schema; retain a bounded redacted stderr tail for diagnosis
- [x] Reuse shared request/result JSON contracts and enforce frame bytes before allocation, item count, input bytes, timeout, cancellation, and shutdown bounds
- [x] Validate exact prefixing/token IDs/masks/truncation/refusal behavior at the Swift boundary
- [x] Return the canonical embedding evidence payload and resource measurements without direct ledger access
- [x] Add protocol tests for wrong ready identity, malformed frames, duplicate/unknown/out-of-order requests, oversized frames/batches, timeout, cancellation, mid-batch exit, restart, kill, and unload
- [x] Prove one model load serves multiple bounded items and that a fresh PFI process reuses completed evidence

Acceptance: the native worker is substitutable for the reference provider at the PFI contract boundary, fails closed, unloads reliably, and creates no provider-owned state.

## P4 — Sequential resource and retrieval comparison

- [x] Benchmark Python/MPS and Core ML `.cpuOnly`, `.cpuAndGPU`, and `.all` policies sequentially when supported
- [x] Measure conversion/model size, cold load, warm latency p50/p95, throughput, sampled process peak RSS, host memory pressure, start/end swap, thermal/power state, failures, and truncation
- [x] Separate cold-load measurements from persistent-worker warm inference and state the sample/item/byte bounds
- [ ] Run public fixture parity first, then confirm retrieval behavior on the existing owner-only Phase-2 corpus without committing item-level details — public parity passed; the owner-only confirmation stopped before enrichment when its new bounded baseline was incomplete/stale.
- [x] Stop a configuration on parity failure, resource-admission pause, swap growth, thermal concern, stale input, or visible host responsiveness loss
- [x] Record whether any operational gain is material enough to justify the conversion and native-tokenizer maintenance burden — public `.cpuOnly` is promising, but the required private retrieval confirmation did not safely run; retain Python/MPS.

Decision rule: adopt Core ML only when every semantic/retrieval gate passes, persistent-worker reuse remains correct, and at least one supported compute policy provides a clear measured deployment benefit in latency, throughput, memory, or operational simplicity without a material regression elsewhere. Otherwise retain Python/MPS and document the exact blocker or unfavorable tradeoff.

## P5 — Closure

- [x] Add a repository-safe versioned Phase-3 decision record with artifact/configuration hashes, aggregate measurements, limitations, and `adopt` or `retain`
- [x] Update STATUS, ROADMAP, LOCAL_MODEL_INVENTORY, and CHANGELOG; update DECISIONS only if an architectural invariant changes
- [x] Pass focused parity/protocol tests, the full Python suite, source compilation, contract fixtures, four skill validations, all Swift builds, fresh-ledger doctor, and `git diff --check`
- [ ] Finish with focused commits and a clean branch

## Explicit deferrals

- Downloading or comparing another embedding model
- Chunk/page retrieval and OCR-heavy documents, which belong to M10
- Visual embeddings, sensitive-media calibration, pHash scaling, and video, which belong to M11
- MCP, SwiftUI, menu-bar UI, managed-vault mode, and commercial packaging, which belong to M12 or later
- A general Swift orchestration engine, Swift-owned database, custom Metal kernels, general DAG, or provider-specific vector store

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
