# M11 Agent-Guided Clustering and Interpretation Status

**Updated:** September 9, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Foundation:** `main` at `35f7bc5eecca2f6e7b1daea2a3278d2fdc26215f`

**Current cursor:** The Tactical Remediation Track (RM-1 through RM-8) and
Schema Migration v23 (`directories` hierarchy with cached file and byte rollups)
are complete. Nested root overlapping is permanently eliminated, compound-file
co-movement (.xmp sidecars, Live Photo .heic/.mov pairs, RAW+JPEG) and macOS
package safety invariants (.app bundles) are enforced, native macOS trash
recycling with complete byte-for-byte undo fidelity is implemented, APFS
zero-byte copy-on-write (`clonefile`) and free space preflight checks are
active, two-tier fast hashing with .pfiignore pruning eliminates scanning
bottlenecks, and the Agent Query Micro-DSL provides token-saving compact table
views. The complete 9-step owner pilot acceptance lifecycle is proven in
`tests/test_owner_pilot_acceptance.py` and `scripts/run_owner_pilot.py` on a
40+ file mixed-format dataset with zero catalog drift. All 218 test suite
targets pass cleanly. The active M11 clustering foundation, Milestone-6 agent
workflow hardening, Milestone-7 durable Case v1 envelope, the bounded
streaming executor, and the M9 inspection/review/outcome foundation are
implemented through schema v23. The case envelope records objective, operating mode,
constraints, status, append-only events, typed links to existing durable
objects, and a bounded pre-registration root preview that registers and
mutates nothing. `case-create`, `case-show`, `case-summary`, `case-link`,
`case-resume`, and `case-root-preview` are compact and cursor/byte bounded,
and a RunSpec may attach to one case within its recorded constraints. For an
admitted root, a RunSpec hashes each committed catalog microbatch, creates a
durable immutable selection/release/job receipt, and may execute that batch
before the scan finishes. Compatible persistent work across that checkpoint's
explicit release jobs shares a bounded batch without merging item leases or
attempts. Resource pressure is recorded in a paused attempt plus compact
workflow release receipt and returns the run in resumable `running` state
without a same-session retry loop; expired leases and cancellations close their
live attempts before queue/job state changes. The disposable real-provider
release candidate uses cached offline BGE Small on 253 generated non-personal
files: it proves two early releases (250 + 3), one worker load, executor and
model batches of 2–4, zero uploads, unchanged sources, no mutation authority,
clean diagnostics, and no-op resume without new jobs or attempts. A separate
deterministic interruption proof expires a live four-item batch and resumes to
five completed artifacts without repeating completed work. Schema v20 also records append-only,
provider-neutral InspectionAttempt v1 rows with bounded subject, provenance,
scope, findings/failures/fallbacks, and meaningful source-identity rechecks.
Schema v21 adds a bounded typed review inbox with immutable review items and
append-only attributable decisions; schema v22 adds non-authorizing outcome
and dependency-impact receipts. Verified co-movement expands a proposal into
a new immutable selection, while ambiguous sidecars/relationships and live
attachment-directory changes fail closed at planning or preflight.
Incomplete or non-hash-ready input still follows the established whole-root
path. M9 selective invalidation is now complete: the read-only
`impact-report` takes explicit changed file/artifact handles and derives the
related selection, cluster, rule, and proposal state from retained immutable
bindings, including a reason and a narrow refresh option. `impact-recompute`
acts on only one requested target through the ordinary immutable path. The
report now also distinguishes current from stale supplied evidence and points
stale evidence to the existing bounded workflow before a dependent refresh.
Recomputation follows only the target selection's explicit refresh lineage,
never another independently created snapshot of the same QuerySpec. The
one delegated bounded-backup review-only pilot is complete. It scanned and
hash-clustered 330 files (193.5 MB) in a separate ignored ledger, found zero
exact duplicate edges, had a clean doctor result, and observed zero source
drift on a final hash reuse scan. No provider/model, proposal, approval,
transaction, or source mutation occurred. The case ended `partially-met`: its
semantic/structural grouping question remains intentionally out of scope for
the hash-only pilot. This does not satisfy M11's richer fixture acceptance or
authorize organization.

The bounded, non-personal mixed-document semantic qualification using the
existing offline BGE Small release (`bge-small-en-v1.5-segments`) is complete via
`scripts/m11_bge_qualification.py` on an isolated, ignored pilot state in `.generated/m11_bge_pilot/`.
It scanned and hashed a 6-document generated corpus (exact invoice duplicates,
Apollo guidance topic pair, early aerospace navigation boundary document, and
heirloom tomato outlier), executed the `text-retrieval-bge-small-segments`
workflow (extracting text then storing 6 bounded segment vectors under model
release `bge-small-en-v1.5-segments`), created an immutable selection, and
compared broad (0.75), balanced (0.85), and fine (0.95) cluster configurations.
Broad clustered the boundary with Apollo flight guidance (groups of 3 and 2,
1 noise); balanced recommended 2 clean groups of 2 (exact pair, Apollo topic
pair) with boundary and outlier isolated as noise; fine isolated only the exact
pair (group of 2, 4 noise). The runner appended a bounded inspection attempt,
recorded an agent suggestion and owner confirmation with an immutable relabel
revision preserving base history, created and resolved an `enrichment-request`
review item for the boundary document, compiled a shadow-only organization
plan (`persist_proposal=False`), verified `doctor` clean, and confirmed zero
source drift. Zero proposals, capability approvals, transactions, or operations
were created, and no filesystem mutation occurred. A completed `case-outcome`
and private report were recorded under `.generated/m11_bge_pilot/report.json`.

PFI remains headless and ledger-owned with no cloud/API, MCP, UI,
automatic model
download, or cluster-authorized filesystem-mutation path. The historical M10
OCR and cloud qualification records below remain evidence, not active work.

The first M7 SigLIP2 qualification is stopped, not selected. The owner-authorized
pinned snapshot was cached outside Git and executed offline through the new
bounded persistent worker: one MPS process, normalized 768-dimensional image
and text vectors, 991 MiB ready RSS, zero observed swap, and no per-image
reload. Its generated non-personal 12-image probe achieved only Recall@3 0.50
(2/4), below the predeclared 0.75 retrieval gate. No ledger or personal files
were opened, and no challenger was downloaded. The evidence is
[`../evaluations/M7_SIGLIP2_LOCAL_QUALIFICATION_2026-09-06.md`](../evaluations/M7_SIGLIP2_LOCAL_QUALIFICATION_2026-09-06.md).

The completed vertical slice pins every cluster run to one immutable selection
and exact current evidence bindings. It supports deterministic exact SHA-256
and verified near-visual components; compatible pinned-vector communities,
density-style noise, and explicitly requested fixed-count groups; and bounded
late fusion of vector, relationship, filename-token, and temporal signals.
All expensive paths declare item, vector-byte, neighbor, comparison, runtime,
and candidate ceilings before persistence. A refusal leaves no completed
partial run. Summaries return validation, representative/boundary handles,
labels, noise, ambiguity, and cursors before member rows.

Agent-suggested interpretations require provider/model/version provenance;
owner-confirmed interpretations append and reference suggestions rather than
deleting them. Derived merge/split/exclude/relabel revisions preserve base
runs; a reweight requires an explicit compatible rerun spec. Any chosen group,
ambiguous subset, or outlier subset becomes an ordinary immutable selection,
which can enter the existing external-agent enrichment boundary or a
shadow-only organization plan but cannot approve or mutate anything.

Focused regression coverage proves v16→v17 migration, contract refusal,
immutable runs, exact and vector grouping, budget refusal without cluster
persistence, bounded comparison, interpretation precedence, derived revision,
cluster selection, shadow planning, doctor, backup/export compatibility, and
skill installation metadata. The new disposable fixture is deliberately small;
mixed-image qualification, a richer broad/balanced/fine review corpus, a
targeted external-agent round, and the owner pilot remain open.

Milestone-6 black-box coverage now exercises ordinary delegated clustering and
adversarial refusal through subprocess CLI calls on disposable roots. Compact
bootstrap, QuerySpec, and evidence-coverage views are cursor/byte bounded;
eight checked-in ClusterSpec examples plus CLI/skill guidance make the
contract discoverable. Missing limits fail cleanly, owner intent preferences
persist and influence comparison diagnostics, derived revisions preserve label
provenance without inventing geometric measurements, and the tested workflow
ends with zero approvals, transactions, or source mutations. The full suite is
177 passing tests.

## Authority map

- [`NORTH_STAR.md`](NORTH_STAR.md): purpose and invariants
- [`../ARCHITECTURE.md`](../ARCHITECTURE.md): implemented schema-v18 architecture and canonical PDF source
- [`../archive/M8_EXECUTION_HARDENING.md`](../archive/M8_EXECUTION_HARDENING.md): retired design RFC retained only for history
- [`PLAN.md`](PLAN.md): only active checklist and acceptance criteria
- [`CASE_AND_STREAMING_EXECUTION.md`](CASE_AND_STREAMING_EXECUTION.md): accepted
  case-lifecycle, inspection/review, co-movement, and streaming-executor design
- [`STATUS.md`](STATUS.md): current cursor, validation, risks, and remaining external work
- [`ACCEPTANCE.md`](ACCEPTANCE.md): requirement-to-evidence release-gate record
- [`DECISIONS.md`](DECISIONS.md): consequential architecture decisions only
- [`../ROADMAP.md`](../ROADMAP.md): M9–M12 product and engineering sequence
- [`../../CHANGELOG.md`](../../CHANGELOG.md): user-visible milestone history

The former phase declaration and separate M8 checklist were merged into this authority set. Git history preserves their detail.

## Operating boundary

PFI remains headless and directly operated by Codex or Claude through repository skills and `bin/pfi`. SQLite is canonical state. Providers produce evidence; they do not mutate files or own the ledger. Organization still requires immutable selection, exact proposal, live preflight, expiring capability, journaled execution, and unchanged-state undo.

The owner-approved private Gate-0 comparison completed fully offline in owner-only state. Both pinned releases achieved complete vector coverage, zero failed evaluation items, and fresh-process zero-item reuse without swap. The aggregate rank review produced seven ties and one BGE win. BGE also won throughput, memory, and vector storage, so corpus expansion is held and BGE is selected for M9 Phase 3. No private paths, query text, item-level judgments, hashes, embeddings, or ledger content entered Git. The aggregate decision is [`../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE2_GATE0_2026-08-31.md).

Phase 3 is now open on `m9-coreml-runtime-qualification`. Core ML is a challenger runtime, not a predetermined deployment choice. The gate freezes public tokenizer/vector/ranking parity fixtures, proves conversion feasibility before native implementation, places any Swift provider behind the existing bounded persistent-worker contract, and compares compute policies sequentially under the same memory, swap, responsiveness, privacy, and reuse constraints as Python/MPS.

Read-only toolchain reconnaissance found that the cached BGE snapshot is complete and its weight hash matches the lock, but neither global Python installation is a trustworthy conversion environment: the Python 3.13 Core ML bindings are incomplete and the Python 3.10 beta environment has dependency conflicts. Phase 3 therefore begins by locking all tokenizer assets and the reference runner, fixing truncation truth, and creating a dedicated pinned conversion environment. No Swift provider is justified until that bounded feasibility gate passes.

That feasibility gate now passes. Commit `79d7b61` records the isolated Python 3.10/Core ML toolchain, exact 30-wheel artifact manifest, offline dynamic-shape float32 conversion recipe, frozen provider-runtime vectors, saved-model spec checks, and fail-closed cleanup. The external 132,986,889-byte package with digest `657c80e72e8280fee0aed1e98364d94d3fddbc9a6890d8a14967b8c3459b00e8` passed nine public vector comparisons and 27 non-tie rank checks under requested `.cpuOnly`: worst maximum absolute error `2.31e-7`, worst RMSE `6.71e-8`, and minimum cosine `0.9999999999991`. These numbers prove conversion parity, not native-tokenizer parity, runtime superiority, or actual hardware placement.

The native provider gate is complete and the deployment decision is **retain Python/MPS**. The focused Swift package exactly matched the frozen tokenizer tensors and public vector/rank thresholds, verified immutable generated-package/configuration identity in its ready frame, and passed bounded persistent-worker and fresh-ledger reuse checks. A sequential public benchmark found `.cpuOnly` faster and lower-memory than Python/MPS, while `.cpuAndGPU` and `.all` had materially worse tails; swap stayed at zero and macOS reported no thermal/performance warning. The required owner-only retrieval confirmation then stopped before native enrichment because its fresh bounded baseline was incomplete/stale. No private content or evidence entered Git, and the private gate must be rerun from a complete unchanged baseline before reconsidering adoption. The aggregate record is [`../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md`](../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md).

The M10 repository-safe document lane is now complete. Its checked-in fixture materializes native text, a scanned-image stand-in, and a long document in disposable state; native extraction and a local command-provider OCR result flow through the ordinary job boundary. Every resulting artifact has an immutable `source:file` edge bound to the catalogued file identity and content SHA-256. Planning sees byte-bounded summaries and an OCR-evidence QuerySpec creates an immutable one-receipt selection. The typed organization compiler, preflight, exact approval limits, journaled move, and undo then prove that evidence scopes review but never grants mutation authority. This is a contract proof, not an Apple Vision accuracy evaluation or owner-archive pilot.

The bounded M11 foundation is also complete. Current hash-bound perceptual artifacts build a transient deterministic pigeonhole-band candidate map from the stricter of the required pHash/dHash thresholds. Any relationship that could satisfy both thresholds remains a candidate; every candidate is then checked with the existing exact two-hash Hamming comparison. The candidate-pair cache refuses before exceeding the explicit budget, and output exposes possible versus generated comparisons and the strategy. The public fixture proves a one-bit match survives candidate generation, sparse hashes perform zero exact comparisons despite six theoretical pairs, and dense hashes refuse at the cap. The map is not persisted and does not become a second authority.

Schema v16 now provides the repository-safe M10 chunk foundation. A separate,
pinned Python/MPS BGE segment release uses the frozen document contract to emit
at most 64 non-truncated, source-bound vectors per file and 1,000 per job. The
engine atomically persists only locators, text SHA-256 values, token counts, and
vectors under an immutable parent artifact; source extraction/OCR remains the
sole text record. Exact duplicate content rematerializes vectors with new
occurrence provenance. Segment retrieval is file-collapsed and bounded, exposes
no copied text, and can be evaluated with the existing hash-pinned manifest
path. Public tests pass; no private archive, query, OCR result, vector, or
report has been opened or committed.

The selected local BGE segment lane has now passed an external non-personal
qualification on 30 SHA-pinned Project Gutenberg native-text packets (490,873
bytes) and 12 reviewed queries. Whole-document vectors produced useful top-3
results for 2/12 queries (Recall@1 .083, Recall@3 .167, MRR .111); source-bound
384-token, file-collapsed segments produced 10/12 (Recall@1 .750, Recall@3
.833, MRR .792). Segment work completed 30/30 files, emitted 321 bounded rows,
peaked at 621,314,048 child-RSS bytes, and had zero swap, resource pauses,
thermal/performance warnings, uploads, tokens, or API cost. SHA rescan reused
30/30 inputs; a fresh repeat produced zero work; doctor was clean. The external
corpus, ledger, and detailed evidence remain outside Git. This retains BGE
segments for local retrieval; it does not select semantic enrichment or grant
organization authority.

The first user-authorized public-source M10 pilot used a dedicated 24-file,
about-9.5-MiB root outside Git. Its final local-only interactive baseline was
complete, doctor-clean, SHA-256-pinned, and backed up; swap remained zero and
the BGE worker exited after the job. The native job completed 26 of 30 items
but stopped on two documents above the explicit 64-segment ceiling and a
492-page PDF above the 100-page extraction ceiling, leaving its downstream
segment item blocked.

A fresh 24-file, about-2.9-MiB short-document public-source root then passed
the same local-only baseline. Native text/PDF extraction and segment work
completed 32/32 with zero swap, no resource pause, and no failure. All eight
Apple Vision OCR calls returned completed text, but their reported confidence
was below the pinned 0.70 policy minimum; the no-fallback policy correctly
made the OCR items terminal failures before downstream segments. Per the active
stop rule, neither pilot ran retrieval evaluation, query judgments,
proposal/capability work, mutation, or undo. The detailed records remain
outside Git. These results qualify bounded refusal and policy enforcement, not
the M10 owner workflow.

Direct cloud JSON is now a narrow alternative to owner-directed agent review,
not an OCR, embedding, or organization route. OpenAI GPT-5.6 Luna, Gemini 3.5
Flash-Lite, and DeepSeek V4 Flash manifests bootstrap disabled and contain no
credential. Any later run requires both explicit arming and cloud-text opt-in;
the engine supplies at most six current BGE source chunks/16 KiB, sends no path
or image, validates strict cited JSON on return, and persists only normalized
evidence plus source/model/prompt/schema/configuration identity and measured
usage. No cloud summary becomes a vector or mutation authority.

The Apple Vision command provider now handles a scan-only PDF locally through
PDFKit. It refuses locked, unreadable, oversized, or over-limit input; renders
at most one page at a time into a private temporary directory; deletes that
render immediately after recognition; and returns page-to-character locators.
The repository-safe fixture and OCR evaluation seam prove source binding,
metrics, and zero-upload contract behavior. They do not qualify Apple Vision
accuracy or page-level visual retrieval.

A separate Tesseract/Poppler local provider implements the same bounded
scan-only-PDF contract and is registered only as an OCR evaluation baseline.
It is not selected, and no newer model is downloaded or introduced.

A fresh, generated non-personal three-page scan-only PDF was hash-pinned in
state outside Git to smoke-test the new local route. Apple Vision returned all
three page locators and text, but aggregate confidence was 0.567 (individual
pages 0.476–0.631), below the immutable 0.70 policy floor. The job failed
closed. Swap was zero before and after; macOS reported neither thermal nor
performance warning. Per the stop rule, Tesseract, OCR evaluation metrics,
selection, retrieval, and every mutation path were not run. This validates a
safe refusal and the route's bounded behavior; it is not OCR quality evidence
and does not justify lowering the threshold or selecting either route.

The next qualification corpus is a separate frozen nine-PDF/eleven-page public
non-personal corpus outside Git. It covers clean and degraded scans,
multi-column layouts, forms, tables, formulas, mixed layouts, and born-digital
PDFs with exact reference transcripts and layout/field checks. The sole newly
authorized download, `ibm-granite/granite-docling-258M-mlx`, was pinned at
revision `e9939db25d2f296c8678d0491c4609a8c596c50a` with all 15 artifact
hashes, Apache-2.0 license, isolated MLX 0.29.1/`mlx-vlm` 0.3.3 runtime,
DocTags prompt/output contract, processor/tokenizer settings, and image limits
outside Git.

Granite's interactive persistent-worker evaluation stopped at 6/9 completed
files. The multi-column page emitted malformed DocTags; two later items then
paused because available memory dropped below the resident-worker safety
budget. The six completed outputs had 0.579 character error rate; observed
worker peak RSS was 1.50 GiB, below the 3 GiB ceiling. Swap remained zero and
macOS reported no thermal/performance warning. The incomplete run is not a
quality or layout win, so Granite is rejected for M10: it is not registered in
the repository, no baseline comparison proceeded, and all weights, runtime,
predictions, ledgers, and detailed reports remain outside Git.

M12 is now decided, not implemented: PFI's first product surface will be a
read-only MCP adapter over existing bounded CLI inspection results. The evidence
is that all proven paths are agent-led through `bin/pfi` and the five skills,
whereas M10 proves only a public disposable workflow and M11 has no
owner-reviewed visual workflow. The decision explicitly excludes direct SQLite
access and every write or capability path. A native review client remains a
later candidate when owner visual-review measurements prove it is the limiting
workflow. The complete rationale, exact permitted surface, exclusions, and
success gate are in
[`../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`](../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md).

## Working foundation

- Schema v18 ledger with forward migrations, diagnostics, verified backup, streaming portable export, structured evaluation measurements, immutable bounded segment vectors, immutable cluster evidence, and the durable case envelope
- Selected-root scan, streamed SHA-256, text extraction, FTS5, and exact duplicates
- Versioned artifacts, corrections, taxonomies, provenance, and typed relationships
- Durable jobs, item attempts, leases, escalation policies, and external-agent import
- Typed query and organization compilers with immutable selections and shadow rules
- Capability-bound move/copy/quarantine, root locks, journal, recovery inspection, and undo
- Evaluation sets, pinned model releases, metrics, reports, and isolated predictions
- EXIF-normalized thumbnails, deterministic dHash/pHash, inferred visual relationships, and bounded native Vision image/scanned-PDF OCR
- A local Tesseract/Poppler scanned-PDF OCR baseline with page locators; its
  comparison with Vision is stopped at the Vision confidence-policy gate
- Optional pinned Nomic, SigLIP2, and sensitive-media local-provider scaffolds; owner-directed external-agent review is the only external evidence path
- Five repository-backed Codex/Claude skills sharing the CLI and ledger
- Offline persistent BGE Small and EmbeddingGemma text providers with immutable preprocessing/output contracts
- Root-relative hash-pinned retrieval-manifest import and release-specific canonical vector evaluation
- Gate-0 importer limits, immutable candidate selections, exact candidate-hash/provider-release vector ranking, and interruption-safe worker cleanup
- A redaction-safe private qualification runner enforcing 12 candidates, eight query-family-covered queries, 50 MiB candidate bytes, exact-content dedupe, source-SHA binding, sequential local models, fresh-process reuse, and owner-only private report/state paths

## Milestone validation

| Milestone | Evidence |
|---|---|
| v0.1 baseline | Disposable scan → hash → extract → search → selection → proposal → move → undo passed; baseline commit `f111c06` |
| v0.2 foundation | Schema migrations, evidence graph, jobs, specs, capabilities, recovery, and complete disposable acceptance reached 17 tests; foundation commit `35f7bc5` |
| M8 evaluation | Schema v7/v8 evaluation and artifact-vector controls, multi-provider reports, and model-release identity reached 22 tests |
| Deterministic/native providers | Media fingerprints and near relationships passed fixtures; Swift Vision OCR compiled and recognized a generated invoice |
| Optional providers (historical) | Nomic/SigLIP2 and Gemini runners were once registered without weight downloads or cloud calls; direct Gemini/cloud runners are now removed, while cached Falconsai ViT executed only as a runtime probe |
| Default ledger | Backed up, migrated to schema v8, bootstrapped with 11 providers/eight workflows/seven policies/seven releases, and passed integrity diagnostics |
| Architecture audit | M8 hardening design and PDF committed at `294d7b8`; 22 tests, source compilation, four skill validations, and representative PDF rendering passed |
| Documentation authority | One plan, one status, and one implemented architecture replace overlapping phase/checklist documents; the M8 RFC is retired to the archive. |
| RC1 safe-scan core | Schema v9 adds scan generations, leases, partial traversal safety, materialization policy, paged hashing, stable-read rejection, and audit rehashing; 30 tests include v8 migration and expired-worker recovery |
| RC1 composite index | Schema v10 adds durable pipeline runs, stages, and attempt history; `pfi index` and `pfi index --resume` cover catalog, hash, deterministic media, relationships, and summary with reuse and refusal tests; 35 tests pass |
| RC2 immutable evidence | Repository JSON Schemas and 18 shared fixtures guard Python/Swift/external contracts. Provider/workflow releases are pinned, completed evidence is trigger-enforced append-only, completion is atomic, and identical bytes reuse content evidence while paths remain distinct. |
| RC3 resource governance | Three profiles enforce byte/peak-memory ceilings and pause on host pressure. Image pixels, PDF pages, text/XML expansion, provider output, pHash comparisons, and vector memory are bounded; linear vector search is streaming top-k with measurements. |
| RC4 agent runtime | A supervised framed-JSONL stub proves one load across several items, heartbeats, bounded frames/batches, timeout/restart, and unload. `runspec-run` composes multi-root baseline/workflow work; `summary` returns cursor/byte-bounded job, selection, evidence, and duplicate views. |
| RC5 acceptance | 62 automated tests and `scripts/rc_demo.py` prove stress/incremental behavior plus baseline → enrichment → search → selection → reviewed capability → move → undo on disposable data. Both Swift providers build, 18 contract fixtures and four skills validate, and fresh/legacy-copy schema-v14 diagnostics are clean. |
| M9 Phase 1 | BGE Small and EmbeddingGemma completed fully offline through ordinary jobs and canonical vectors on a fresh schema-v15 ledger. Both scored 1.0 Recall@1/MRR on the deliberately simple fixture; BGE used 12,288 vector bytes and about 497 MiB peak worker RSS versus 24,576 bytes and about 900 MiB for Gemma. Durable resume, malformed-input refusal, zero-item unchanged reuse, bounded summaries, and clean diagnostics passed; 64 tests pass. |
| M9 Phase 2 preflight | Candidate snapshots cover every file, actual built-in extraction bytes must match the pinned source SHA, evaluation refuses missing/moved/changed input, ranking requires the exact pinned provider release/configuration, and manifest limits create an immutable enrichment selection. Private SQLite/report state is owner-only; exact duplicates and non-text candidates refuse before indexing; persistent workers close on all exits; resident-worker admission avoids double-charging model memory; a disposable two-document rehearsal completed both models plus fresh-process reuse; and 90 tests pass. No private corpus was processed before owner approval. |
| M9 Phase 2 Gate-0 prepare | The approved private root was frozen outside Git as 12 unique text-rich candidates and eight query-family-covered judgments. The resumable baseline completed, the immutable selection and candidate snapshot were imported, bounded summary handles and diagnostics were recorded privately, owner-only modes were verified, and no model ran. One bounded resume now handles an otherwise clean iCloud baseline whose first hash pass reports only transient stale reads. The full suite reaches 91 tests. |
| M9 Phase 2 decision | Both offline releases completed sequentially with 12/12 vector coverage, eight evaluated queries, zero failures/uploads, no swap, and fresh-process zero-item reuse. BGE achieved nDCG@3 0.9880 versus Gemma 0.9437, exact grade-3 top-one results on 8/8 queries versus 7/8, about 9.7× document throughput, lower peak memory, and half the vector storage. BGE is selected; larger whole-document testing is held because every long input was truncated and M10 chunk/page retrieval is the correct next quality intervention. |
| M9 Phase 3 conversion feasibility | The cached BGE release converted fully offline to a dynamic 1–512-token float32 ML Program outside Git. Frozen tokenizer tensors and provider-runtime vectors, saved-model input/output spec, nine vector cases, 27 rank checks, exact toolchain packages, and wheel artifacts all passed fail-closed validation. Core ML remains only a challenger until the Swift provider and resource matrix pass. |
| M9 Phase 3 native decision | The Swift/Core ML challenger passed exact public tokenizer/vector/rank parity, ready-identity, persistent-worker, reuse, and sequential resource tests. Public `.cpuOnly` improved cold load, fixture throughput, and measured memory without swap or thermal warnings, but the owner-only retrieval confirmation stopped on incomplete/stale baseline input before model work. Python/MPS remains selected; no native provider release is registered for ordinary work. |
| M10 public document workflow | Public native text and local OCR fixture evidence is hash-bound with direct immutable `source:file` provenance and compact summary-first inspection. A QuerySpec selects only the OCR receipt, then a typed proposal passes preflight and a single-use one-item/one-byte-bounded approval before journaled move and undo restore the disposable root. No provider writes SQLite or the root. |
| M11 pHash candidates | Current 64-bit perceptual artifacts build a transient deterministic pigeonhole-band candidate map using the stricter required hash threshold. The candidate cache is bounded by the explicit comparison limit, while every candidate still passes exact pHash and dHash Hamming checks before an inferred/unreviewed relationship is recorded. Public sparse, near-match, and dense refusal fixtures pass. |
| M10 chunk retrieval foundation | Schema v16 persists immutable source-bound BGE segment vectors with exact-content rematerialization, 64-per-file/1,000-per-job refusal, no-text locators, file-collapsed bounded ranking, immutable selections, and hash-pinned evaluation. One 24-file public-source pilot stopped at two 64-segment refusals and one 100-page extraction refusal; a fresh 24-file short-document pilot passed native 32/32 but stopped when all eight completed Vision results fell below the pinned OCR confidence policy. Both had zero swap; evaluation and mutation remain unqualified. |
| M10 bounded scanned-PDF OCR route | Apple Vision and an evaluation-only Tesseract/Poppler baseline now open scan-only PDFs locally, refuse above 100 pages/16 million rendered pixels per page/two million characters, render one temporary page at a time, and return page-to-character locators. A generated three-page route fixture returned Vision text but failed the 0.70 confidence floor at 0.567; no comparison, metric, or route selection proceeded. |
| M12 surface decision | The first product-surface sequence is a read-only MCP adapter over existing bounded agent-inspection operations. The decision makes no client, schema, provider, or authority change; visual-review evidence is insufficient to choose a native review client. |
| M11 Case v1 | Schema v18 adds the thin durable case envelope: objective, operating mode, constraints, status, append-only trigger-enforced events/links, proposed/admitted roots with bounded pre-registration preview (counts, bytes, facets, depth/fan-out, inaccessible, placeholders, packages, sidecars), compact `case-*` CLI operations, and RunSpec `case_id` attachment with path-scope, `stop_before`, `max_roots`, `max_files`, and `max_input_bytes` refusal. Focused tests cover migration, immutability, refusal side effects, bounded output, admission, linking, resume, doctor, backup/export, and black-box CLI behavior on disposable fixtures with zero approvals, transactions, or source mutations. |
| M9 selective invalidation | `impact-report` is a read-only, bounded report over explicit changed file/artifact handles. It compares immutable selection snapshots, declared QuerySpec evidence dependencies, and pinned cluster vector inputs, then reports only related selections, clusters, rules, and proposals as current or stale with a reason and one narrow refresh option. Supplied evidence is itself reported current or stale and stale evidence directs the user to the existing bounded workflow; no provider is scheduled. `impact-recompute` refreshes one explicit target through the existing immutable selection/cluster/rule/proposal path without an automatic dependency walk, following only the target's explicit selection-refresh lineage. Disposable fixtures prove source-identity and newer-evidence invalidation, retained prior records, independent QuerySpec executions, and one-target recomputation with no source mutation. |
| Disposable case/review acceptance | A three-file disposable root now proves the review-only Case path end to end: case preview/admission, scan/hash, immutable selection, exact-duplicate clustering, durable matched-identity inspection, case review item and attributable owner decision, completed outcome receipt, and bounded case/review/outcome summaries. It asserts zero proposals, approvals, transactions, or operations and byte-identical sources before/after. |
| Delegated review-only pilot | One bounded owner backup export ran in a separate ignored ledger with a 500-file/250 MB cap. Two complete hash scans covered 330 files / 193.5 MB; the final scan reused every hash and observed no source drift. Exact-content clustering yielded 330 singleton groups and zero duplicate edges; doctor was clean. The `partially-met` Case outcome records that no model/provider, review decision, proposal, approval, transaction, or filesystem mutation occurred. The private receipt/report remains outside Git. |
| M8 streaming release candidate | A generated 253-file root ran through cached offline BGE Small while scan checkpoints released 250 + 3 selections. One persistent worker executed real executor/model batches of 2–4; zero bytes uploaded, zero mutation records, unchanged source hashes, clean doctor, and no-op resume all passed. A deterministic interruption/lease-expiry recovery test proves four live batch attempts close as expired and resume to five artifacts without duplicate completion. |
| Mixed-document Case/review acceptance | A six-file disposable fixture (exact duplicate pair, topical vector pair, ambiguous boundary document, and unrelated outlier) proves the document-side M11 workflow: comparing broad/balanced/fine configurations, deterministic memberships and boundary/noise isolation, agent-suggested and owner-confirmed labeling, immutable derived revision retaining base history, a boundary-only enrichment-request review item and attributable decision, cluster-backed useful selection, shadow-only organization planning, and verified zero approvals, transactions, operations, or source mutations. |

## Completed M9 Phase 1

The repository-safe lane is complete. [`../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md`](../evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md) records exact revisions, configuration, commands, measurements, limitations, and the provisional decision. BGE Small is the low-memory reference; EmbeddingGemma remains the realistic-corpus challenger. Perfect fixture quality proves the harness, not model superiority.

The detailed sequence and acceptance criteria live only in [`PLAN.md`](PLAN.md).

## Known implementation risks

- PFI now persists the durable case spine, inspections, review decisions,
  co-movement enforcement, and outcome/impact receipts. Selective invalidation
  is deliberately computed read-only from explicit source/evidence handles;
  it preserves immutable history and offers only a one-target explicit refresh,
  rather than an automatic dependency walker.
- The executor now proves streaming release, bounded persistent batching, and
  interruption recovery. Fine-grained database-round-trip, coverage-SQL, and
  JSON-vector-transport tracing remains deferred until a larger measured corpus
  identifies it as the limiting cost.
- Co-movement enforcement is conservative: deterministic RAW/JPEG/XMP units
  and verified exact/accepted-user relationships expand safely, while unknown
  Live Photo, subtitle, bundle, and attachment conventions require explicit
  relationships or refuse for review. Broader format recognition needs
  disposable evidence before an owner mutation pilot.

- Disposable agent role-play completed the safe clustering path through
  comparison, labeling, revision, ambiguity/noise selection, cluster-backed
  selection, and shadow planning with zero approvals or transactions. It also
  exposed workflow defects now tracked in the active plan: one missing-limit
  path raises an uncaught `KeyError`; valid specs are difficult to discover;
  bootstrap/query/coverage output is too verbose; derived revisions can
  overstate cohesion and hide base labels; and diagnostic comparison does not
  yet account for a recorded granularity preference.
- Band candidate generation is intentionally transient and bounded. A persistent/rebuildable index is not justified yet; future scale work must measure corpus size, candidate rate, memory, and exact-verification cost first.
- Coverage is bounded-memory for agent summaries but still performs per-file evidence lookups; batched SQL is a measured optimization target.
- The RunSpec compiler intentionally composes baseline and registered workflow jobs; evaluation/query/proposal stages remain explicit typed CLI operations rather than a general workflow engine.
- External review exports absolute paths; privacy-preserving contact sheets/redaction remain future work.
- Trusted `command-json` executables are a plugin boundary, not a sandbox.
- Rename continuity and hard-link modeling remain best effort.
- Whole-document segment retrieval intentionally refuses inputs above its
  extraction and segment ceilings. OCR now retains page-to-character locators,
  but segment rows remain document-character-bound; physical page identity and
  page-level visual retrieval remain later M11 work.
- OCR completion does not imply acceptance: the policy retains its configured
  confidence floor and fails closed when no permitted fallback exists. Lowering
  that floor requires a versioned, manually reviewed policy decision.

## Model and external validation deliberately remaining

- A local visual-embedding lane is required rather than conditional on
  pHash/metadata insufficiency. The pinned SigLIP2 model was downloaded only to
  an external temporary qualification cache and its repository adapter is now
  a bounded offline persistent worker. The generated 12-image probe met the
  resource gate at about 991 MiB ready RSS, one load, 36,864 vector bytes, and
  zero swap, but text-to-image Recall@3 was 0.50 against the predeclared 0.75
  floor. SigLIP2 therefore remains a candidate, not a default; grouping/fusion,
  ordinary-job reuse, and the complete visual acceptance corpus remain open.
- Reconsider Core ML adoption only after a complete unchanged owner-pilot baseline and an explicit resource/evaluation decision; the qualified challenger remains unselected.
- Calibrate sensitive-media thresholds on an owner-labeled private corpus; Apple system analysis is disabled by current host policy.
- The frozen non-personal corpus now exists, but the sole authorized Granite
  challenger stopped on malformed output and resource admission before baseline
  comparison. Do not add another challenger or resume it without new owner
  direction; any future Vision confidence-policy change still requires a
  versioned policy and model decision, not a retry of a failed fixture.
- Public-first cloud semantic comparison is ready but unrun: freeze the public
  corpus/annotations outside Git, then explicitly arm one provider at a time
  with supplied keys and a total ceiling at or below $3. No owner source enters
  this lane before a recorded public decision and new opt-in.
- Convert measured winners to Core ML only when conversion improves the actual deployment path.
- Run broader personal-folder pilots only after the disposable release-candidate acceptance suite passes.

## Next action

Selective M9 invalidation, one bounded review-only pilot, the deterministic
mixed-document Case/review acceptance fixture, and the bounded BGE Small
qualification on generated mixed documents are complete. The next
repository-backed implementation slice is the deterministic mixed-image
fixture with the qualified local visual release and rerun visual qualification
through the ordinary streaming job path. Do not begin another owner pilot or
any organization action without new direction.

Preserve the stopped SigLIP2 evidence and working offline persistent-worker
contract, but rerun visual qualification through the ordinary streaming job
path before authorizing a challenger. Do not lower the 0.75 floor or select the
generated probe as full acceptance. Keep cloud/API, MCP, UI, owner mutation,
and the stopped OCR challenger lanes deferred.
