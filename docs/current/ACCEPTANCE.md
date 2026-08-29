# Release-Candidate Acceptance Record

**Branch:** `m8-headless-codex-pipeline-lab`

**Accepted:** August 29, 2026

**Scope:** Headless, selected-root, Codex/Claude-operated Personal File Intelligence

## Outcome

PFI satisfies the M8 release-candidate goal without downloading large models, invoking paid cloud services, building MCP/SwiftUI, introducing managed-vault storage, or mutating personal directories. All mutation acceptance used generated temporary roots.

## Requirement evidence

| Requirement | Authoritative evidence |
|---|---|
| Resumable baseline index | `pfi index`, `pfi index --resume`, schema-v10 pipeline runs/steps/attempts, and `tests/test_pipeline.py` |
| Partial scan and stale-read safety | Scan generations plus incomplete traversal, cancellation, changing-input, lease, and migration tests in `tests/test_scanner_hardening.py` |
| Strict cross-language providers | Nine JSON Schemas, 18 shared contract fixtures, engine-side validation, two compiling Swift packages, command/external/persistent adapter tests |
| Atomic immutable evidence | Schema-v11–v14 release/evidence tables and triggers; failpoints across artifact/vector/provenance/item/attempt completion in `tests/test_jobs.py` |
| Duplicate-content reuse | One content-evidence row and one provider attempt materialize occurrence artifacts for identical bytes; paths/corrections/selections remain file-scoped |
| Resource and complexity bounds | Three profiles, host-pressure pause, hard byte/peak refusal, image/PDF/text/DOCX/frame limits, pHash comparison ceiling, bounded vector top-k, and stress tests |
| Persistent model runtime | Framed JSONL ready/batch/heartbeat/result/shutdown protocol, one-load fixture, bounded frames/batches, timeout and crash/restart tests |
| Small RunSpec | Schema-validated multi-root baseline/workflow composition with stable child handles and resume in `src/pfi/runs.py` and `tests/test_runs.py` |
| Agent-efficient inspection | Cursor/row/byte-bounded job, selection, evidence, and duplicate summaries with facets, samples, truncation, and stable handles |
| Search and mutation safety | QuerySpec → immutable selection → OrganizationSpec → proposal → preflight → expiring exact capability → journaled transaction → verified undo |

## Acceptance commands

```sh
python3 -m compileall -q src examples/providers scripts
PYTHONPATH=src python3 -m pytest -q
scripts/rc_demo.py
swift build --package-path providers/apple-vision-ocr
swift build --package-path providers/apple-sensitive-content
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/pfi-index-files
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/pfi-enrich-files
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/pfi-search-files
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/pfi-organize-files
```

Observed release-gate results:

- 62 tests passed.
- The disposable demo completed baseline, zero-rehash rerun, enrichment, evidence search, immutable selection, proposal, reviewed capability, move, undo, oversized-input refusal, and clean diagnostics.
- Both Swift packages built successfully.
- All 18 contract cases and four skills validated.
- A fresh ledger bootstrapped at schema v14 and passed `doctor`.
- A copied real schema-v8 ledger migrated, re-bootstrapped, and passed schema-v14 `doctor`; the live ledger was not modified.

## Commit sequence

| Commit | Milestone |
|---|---|
| `ab99161` | Consolidate documentation authority |
| `e901562` | Harden incremental scan generations |
| `271d978` | Add resumable baseline index pipeline |
| `670e7e7` | Harden evidence execution and agent orchestration |
| `79dff7b` | Add disposable release-candidate acceptance |

## Deliberate post-release work

- Benchmark pinned Nomic, SigLIP2, sensitive-media, and optional cloud challengers on real evaluation sets.
- Calibrate thresholds and abstention behavior with owner-reviewed labels.
- Add a rebuildable ANN index or pHash candidate index only after measured corpus thresholds justify it.
- Consider MCP, a native SwiftUI application, or managed-vault extensions only after headless usage proves the needed product surface.

These are product/evaluation phases, not missing release-candidate safety guarantees.
