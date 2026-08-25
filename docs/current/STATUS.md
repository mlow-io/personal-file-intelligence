# Build Status Ledger

**Updated:** August 25, 2026  
**Current cursor:** M8 - Headless Codex-Operated Pipeline Lab

## Baseline already complete

- Standalone Git repository and JSON-first `pfi` CLI
- SQLite v1 ledger
- Selected-root scanning and SHA-256 hashing
- Plain text, PDF, and DOCX extraction
- FTS5 search and optional MPS text embeddings
- Versioned external evidence import
- Exact duplicate reports
- Sensitive-media tier scaffold and agent-review fallback
- Immutable selections and plan hashes
- Same-root no-overwrite move, journal, and undo
- Four shared Codex/Claude skills

Baseline commit: `f111c06 feat: add headless personal file intelligence kit`

## Completed milestones

- M1 - Durable project state
- M2 - Ledger lifecycle and diagnostics
- M3 - Evidence graph, requirements, taxonomies, and relationships
- M4 - Jobs, providers, and escalation
- M5 - Query and organization compiler
- M6 - Transaction expansion and capabilities
- M7 - Agent surface and end-to-end acceptance

## Current milestone

The v0.2 foundation remains preserved on `main` at `35f7bc5`. This branch now builds evaluation infrastructure and interchangeable perceptual/model pipelines while Codex directly operates the system through terminal skills and CLI contracts.

## Validation history

- 2026-08-25: Four baseline tests passed.
- 2026-08-25: Disposable scan, hash, text extraction, FTS search, saved selection, exact duplicate report, proposal, preflight, move, and undo passed.
- 2026-08-25: Four skills validated and were linked into both `~/.codex/skills` and `~/.claude/skills`.
- 2026-08-25: Existing default ledger migrated from schema v1 to v2 without data loss.
- 2026-08-25: `doctor --no-paths` reported SQLite integrity OK and zero consistency issues.
- 2026-08-25: Verified SQLite backup created and recorded with SHA-256.
- 2026-08-25: Seven automated tests passed after migration and maintenance work.
- 2026-08-25: Evidence coverage exercised missing, ready, stale, and corrected states.
- 2026-08-25: Taxonomy immutability, artifact provenance, and exact duplicate relationships validated.
- 2026-08-25: Nine automated tests passed after the evidence knowledge layer.
- 2026-08-25: Built-in text jobs completed once and resumed without repeating successful items.
- 2026-08-25: External-agent request/export/import and expired-lease recovery validated.
- 2026-08-25: Eleven automated tests passed after provider and job orchestration.
- 2026-08-25: Identical QuerySpec runs reused the same immutable selection; changed membership produced an explicit refresh diff.
- 2026-08-25: Organization compilation produced stable plans and saved-rule shadow runs diffed projected actions.
- 2026-08-25: Thirteen automated tests passed after typed intent compilation.
- 2026-08-25: Plan-bound capabilities rejected effect mismatch and protected move/copy/quarantine execution.
- 2026-08-25: Verified copy and private quarantine both completed and undid without altering the original bytes.
- 2026-08-25: Fifteen automated tests passed after transaction expansion.
- 2026-08-25: Four updated skills passed `quick_validate.py` and remained linked into both Codex and Claude.
- 2026-08-25: Complete disposable index → needs → providers → external result → query → organization → capability → move → undo acceptance test passed.
- 2026-08-25: Seventeen automated tests passed, including the trusted JSON-command provider skeleton; source compilation and diff checks passed.
- 2026-08-25: Default ledger migrated to schema v6, bundled stack bootstrapped, and `doctor --no-paths` reported zero issues.
- 2026-08-25: Post-bootstrap verified backup created at `ledger-20260825T093826_014695_0000.sqlite3` with SHA-256 `a5bd334a1b008f04997b36a883e3187c879ebd0c6312d123743bf84b9d35c2f5`.
- 2026-08-25: Schema v7 added immutable model releases, hash-pinned evaluation sets, append-only annotation corrections, isolated predictions, resource/cost/privacy measurements, task metrics, and durable reports.
- 2026-08-25: Nineteen automated tests passed, including command-provider evaluation, external-agent result import, calibration/cost accounting, correction history, and proof that benchmark predictions do not become production evidence.
- 2026-08-25: Deterministic media provider added EXIF-aware normalized thumbnails, content-addressed derived storage, dHash/pHash evidence, and bounded inferred near-duplicate relationships.
- 2026-08-25: Twenty automated tests passed after perceptual media processing; exact SHA identity remains distinct from reviewable visual similarity.
- 2026-08-25: Native Swift Apple Vision provider compiled in release mode and successfully recognized a generated invoice image using macOS 26 structured document recognition; OCR remains local and reports structured content plus confidence.
- 2026-08-25: Schema v8 bound binary vectors one-to-one to immutable evidence artifacts. Declared evidence dependencies now block downstream job items until current upstream artifacts exist, then record exact provenance.
- 2026-08-25: Nomic 768d and SigLIP2 Base 224 local runners, provider manifests, workflows, policies, model releases, and exact Hugging Face commit locks were added without downloading weights.
- 2026-08-25: Twenty-one automated tests passed, including dependency release, vector persistence, upstream provenance, and pinned-release vector search. Disposable schema-v8 bootstrap and diagnostics passed with zero issues.
- 2026-08-25: Optional Gemini Embedding 2 and Gemini 3.7 Flash providers were added behind explicit environment credentials and cloud policy. No cloud request was made; credentialed evaluation remains pending.
- 2026-08-25: Multi-release/repeated provider benchmarking, document/OCR/retrieval corpus templates, and a model-decision record template completed the first evaluation control plane. The updated enrichment skill passed validation and remains shared by Codex and Claude.
- 2026-08-25: Sensitive-media consensus now combines separate Apple system and pinned ViT evidence, accepts only agreement, and escalates ambiguity to non-cloud review. The Swift provider compiled; live probing showed Apple analysis disabled by the current macOS policy setting.
- 2026-08-25: Twenty-two tests passed; schema-v8 bootstrap registered 11 providers, eight workflows, seven policies, and seven model releases with zero diagnostic issues.
- 2026-08-25: The default ledger was backed up to `ledger-20260825T101921_674480_0000.sqlite3` (SHA-256 `1f0997eff00fc9b71928422ec85bd817a52fb19a7042cf450f4343e81a964087`), bootstrapped with the complete M8 registry, and passed integrity/consistency diagnostics with zero issues.
- 2026-08-25: The pinned Falconsai ViT loaded from the local cache on MPS and classified a synthetic safe landscape with unsafe score `0.00432`. Its slow image processor is now explicit to prevent a future Transformers default from silently changing benchmark output. Nomic and SigLIP2 weights remain intentionally undownloaded pending a bounded pilot corpus.

## Known risks

- Rename continuity is best effort.
- Model IDs and sensitive-media thresholds are intentionally unselected.
- External review exposes explicit local paths and needs redaction/contact-sheet privacy modes before broader distribution.
- The bundled runner is synchronous; there is no launchd worker or background scheduling UI.
- Partial transactions support inspection and safe undo/replan, not forward resume.
- QuerySpec evaluation is optimized for personal corpora, not millions of files or server concurrency.
- Registered `command-json` providers are trusted local executables and are not sandboxed by PFI.
- Perceptual hashes, calibrated image embeddings, Vision OCR, and production sensitive-media models remain provider work.
- MCP and the native SwiftUI control plane are not implemented yet.

## Next action

Create the first owner-labeled private corpus from a bounded folder, then intentionally download and benchmark only the relevant local candidates. Do not add a third sensitive model until the first two-candidate error analysis shows an independent failure mode worth covering.
