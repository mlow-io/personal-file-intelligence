# Build Status Ledger

**Updated:** August 27, 2026
**Current cursor:** M8.1 - Execution and Contract Hardening

## Baseline already complete

- Standalone Git repository and JSON-first `pfi` CLI
- SQLite ledger migrated through schema v8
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

The v0.2 foundation remains preserved on `main` at `35f7bc5`. M8 evaluation infrastructure and initial deterministic/local/cloud provider scaffolds are present. The current gate is now M8.1: harden incremental indexing, provider contracts, atomic evidence persistence, immutable releases, resource admission, complexity limits, local-model workers, and compact agent summaries before broad model downloads or a real-corpus enrichment run.

Canonical design: [`M8_EXECUTION_HARDENING.md`](M8_EXECUTION_HARDENING.md)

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
- 2026-08-27: Audited the current scanner, hashing, media, relationship, vector, workflow, evidence, job, and export paths against the earlier Rote Organizer, Gemini Organizer, File Scanner, and MediaVault lessons.
- 2026-08-27: Persisted the canonical M8.1 design for scan generations, partial traversal safety, iCloud hydration policy, content-scoped evidence, JSON Schema contracts, engine-owned atomic completion, resource profiles, byte-bounded queues, complexity ceilings, persistent model workers, summary-first agent tools, and minimal `RunSpec` orchestration.
- 2026-08-27: Rendered the matching 11-page technical-memo PDF, verified its metadata and renderability, and visually inspected representative first, middle, and final pages.
- 2026-08-27: Twenty-two automated tests passed; source compilation, diff checks, and all four repository skill validations passed after the documentation reconciliation.

## Known risks

- Rename continuity is best effort.
- Model IDs and sensitive-media thresholds are intentionally unselected.
- External review exposes explicit local paths and needs redaction/contact-sheet privacy modes before broader distribution.
- The bundled runner is synchronous; there is no launchd worker or background scheduling UI.
- Partial transactions support inspection and safe undo/replan, not forward resume.
- The scanner still materializes hash candidates and uses whole-run seen-file state; incomplete-traversal and iCloud-placeholder semantics need hardening before a broad scan.
- Provider completion is not yet one explicit all-or-nothing transaction, and completed artifact UPSERT behavior needs to become immutable generation behavior.
- Production workflow definitions can still be replaced under the same version and need immutable workflow releases.
- Byte-derived evidence is still file-scoped, so exact duplicate occurrences can repeat OCR or embedding work.
- Near-duplicate relationship building is pairwise and a 10,000-file cap still permits 49,995,000 comparisons.
- Vector retrieval and some evidence/query paths materialize whole result sets; they remain personal-corpus prototypes until bounded summaries and measured thresholds land.
- Resource declarations, byte-bounded queues, memory-pressure admission, and persistent model workers are not implemented.
- Registered `command-json` providers are trusted local executables and are not sandboxed by PFI.
- Perceptual hashes and Vision OCR exist; calibrated image embeddings and production sensitive-media thresholds remain evaluation work.
- MCP and the native SwiftUI control plane are not implemented yet.

## Next action

Implement the M8.1 hardening sequence in `M8_IMPLEMENTATION.md`, beginning with scan generations/partial semantics and the shared JSON contract layer. Reach the first usable checkpoint—safe incremental indexing, atomic immutable evidence writes, resource/complexity bounds, bounded decoding, and summary output—on a disposable stress corpus. Then index one owner-selected bounded directory and intentionally download only the local candidates needed for its evaluation sets. Do not add a third sensitive model until the first two-candidate error analysis shows an independent failure mode worth covering.
