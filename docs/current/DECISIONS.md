# Architecture Decision Ledger

Decisions are append-only. A later ADR may supersede an earlier one but should not erase it.

## ADR-001 - One canonical SQLite ledger

**Status:** Accepted  
**Decision:** Files, observations, evidence, jobs, selections, rules, proposals, approvals, and transactions share one canonical SQLite database. Derived indexes remain rebuildable.  
**Reason:** Agents and interfaces need one recoverable source of truth.

## ADR-002 - Referenced-root mode first

**Status:** Accepted  
**Decision:** The immediate tool indexes selected folders in place. Managed content-addressed media storage is a later operating mode.  
**Reason:** Desktop organization should not require copying all data into a new vault.

## ADR-003 - Models produce evidence, not authority

**Status:** Accepted  
**Decision:** Model output is versioned evidence or a proposal input. It cannot directly mutate files.  
**Reason:** Confidence is not equivalent to consequence tolerance or authorization.

## ADR-004 - Workflow skills above shared tools

**Status:** Accepted  
**Decision:** Maintain a small set of workflow-level skills that call the same CLI and ledger. Do not create a separate skill or database per model.  
**Reason:** Model choice should remain an enrichment configuration, not fragment the product.

## ADR-005 - Exact plan-bound approval

**Status:** Accepted  
**Decision:** Mutation requires preflight plus approval bound to an exact plan hash. Future capability approvals will add actor, scope, effect, limits, and expiration.  
**Reason:** A conversational yes must not authorize a different or stale plan.

## ADR-006 - Python headless core, Swift product authority later

**Status:** Accepted  
**Decision:** Python is used for rapid personal tooling and model ecosystem access. RoteOrganizerMac remains the eventual native product/control-plane candidate, and any integration must preserve stable domain contracts rather than duplicate state.  
**Reason:** This gets a usable system running now without forcing Python to become the final Mac UI architecture.

## ADR-007 - Ordered forward-only schema migrations

**Status:** Accepted

**Decision:** The ledger records every schema migration and applies contiguous, transactional, forward-only migrations. A binary refuses to open a ledger created by a newer schema version.

**Reason:** The ledger will become valuable personal infrastructure; silent schema guessing or destructive downgrade behavior is unacceptable.

## ADR-008 - Evidence readiness is workflow-specific

**Status:** Accepted

**Decision:** Evidence coverage is evaluated against versioned workflow requirements rather than a universal “enriched” flag. Applicability, provider constraints, input identity, age, status, and confidence remain explicit.

**Reason:** Search, sensitive-media review, document organization, and future managed-vault ingestion need different evidence and risk thresholds.

## ADR-009 - Corrections and relationship authority remain separate

**Status:** Accepted

**Decision:** A user correction overrides the effective value without modifying model artifacts. Relationships label authority as exact, inferred, or user and keep confidence separate from review state.

**Reason:** The system must learn from owner decisions without rewriting history or presenting model similarity as mathematical identity.

## ADR-010 - Providers are replaceable evidence producers

**Status:** Accepted

**Decision:** Providers advertise evidence capabilities and emit the common artifact contract. Built-in, trusted local command, and external-agent adapters share durable job items and attempts.

**Reason:** Swift/Core ML, Python/MPS, small local models, cloud APIs, Codex, and Claude must be interchangeable tiers rather than separate organizers.

## ADR-011 - Resume at item boundaries with expiring leases

**Status:** Accepted

**Decision:** Workers claim one durable item with a time-bounded lease. Attempts are append-only, successful items are not repeated, and expired leases require a visible recovery transition.

**Reason:** Long scans and model runs must survive process crashes and agent-session boundaries without ambiguous duplicate work.

## ADR-012 - Agents author typed intent; deterministic code compiles it

**Status:** Accepted

**Decision:** Natural-language interpretation ends at versioned QuerySpec and OrganizationSpec contracts. Deterministic code evaluates predicates, snapshots files, resolves ordered rules, validates paths/collisions, and constructs exact plans.

**Reason:** This keeps language flexibility while making repeated organization requests inspectable, testable, token-efficient, and stable across model changes.

## ADR-013 - Refresh creates a new selection and a diff

**Status:** Accepted

**Decision:** An unchanged query and snapshot reuse an immutable selection. Changed results create a new selection linked to the prior snapshot with added, removed, and unchanged counts.

**Reason:** A saved rule must never make an old approval appear to cover newly discovered files.

## ADR-014 - Plan hash is necessary but not sufficient authority

**Status:** Accepted

**Decision:** Execution requires a persisted, single-use capability bound to proposal, exact plan hash, actor, effects, roots, item and byte ceilings, and expiration.

**Reason:** A copied hash or old conversational approval must not grant durable or broader filesystem authority.

## ADR-015 - Quarantine is an effect, not a folder convention

**Status:** Accepted

**Decision:** Quarantine destinations are controlled by the engine under private state, tracked in their own ledger, and reversible while unchanged. They cannot be supplied as arbitrary caller paths.

**Reason:** Moving a sensitive or suspicious file to a user-visible folder is operationally and semantically different from isolating it.

## ADR-016 - Cross-volume removal follows verified copy only

**Status:** Accepted

**Decision:** A cross-volume quarantine copies bytes, verifies SHA-256, and only then removes the source. Ordinary move remains same-root. Copy never removes its source.

**Reason:** Filesystem rename guarantees do not cross volumes; verification must precede any irreversible source removal.

## ADR-017 - M8 remains headless and Codex-operated

**Status:** Accepted

**Decision:** The next phase is operated directly by Codex through repository skills, `bin/pfi`, and terminal-visible JSON artifacts. Work focuses on evaluation infrastructure and interchangeable deterministic, local-model, cloud-model, and review providers. MCP, SwiftUI, and the consumer product shell are explicitly deferred.

**Reason:** The v0.2 engine is already usable from an agent. Proving pipelines and selecting models with real measurements creates immediate personal value and stabilizes the contracts that later interfaces should expose, without spending time on a premature control surface.

## ADR-018 - Evaluation truth and predictions are a separate authority domain

**Status:** Accepted

**Decision:** Evaluation membership is immutable and hash-pinned. Ground truth has append-only correction history. Model predictions and benchmark reports live in evaluation tables and never become production artifacts merely because a benchmark ran. Every run names an immutable model release containing the provider configuration hash, model revision, and release configuration.

**Reason:** Mixing gold labels, experimental predictions, and operational evidence would contaminate both retrieval and model selection. A provider name alone is not sufficient experimental identity.

## ADR-019 - Perceptual hashes precede learned visual models

**Status:** Accepted

**Decision:** Image processing begins with EXIF-normalized thumbnails and deterministic dHash/pHash. Hash similarity is stored as inferred, unreviewed relationships with explicit Hamming distances. A learned image/text embedding model remains the next tier for semantic or composition similarity and retrieval; it does not replace exact SHA-256 identity or deterministic hashes.

**Reason:** The deterministic tier is effectively free, reproducible, local, and strong for recompression/resize variants. Learned embeddings cover a different failure surface and should consume only the work that benefits from them.

## ADR-020 - Derived evidence declares and records upstream artifacts

**Status:** Accepted

**Decision:** A workflow requirement may name `config.input_evidence`. Its job item remains blocked until current upstream artifacts exist. When it runs, the provider receives only those explicit inputs and the output artifact records provenance edges to them. Embedding bytes live in `vector_artifacts` bound to the full artifact identity rather than only a model/file tuple.

**Reason:** OCR → embedding → classification/retrieval is a pipeline, not an unordered bag of jobs. Explicit dependencies prevent races and duplicate preprocessing; artifact-bound vectors retain input, provider configuration, and version identity needed for reproducibility.

## ADR-021 - Cloud execution is an explicit measured challenger

**Status:** Accepted

**Decision:** Bundled cloud providers require environment-only credentials and a specifically named cloud policy. They report uploaded bytes, service usage, and estimated list-price cost. Bootstrap registers them but never invokes them. Stable opaque service aliases are pinned by model ID, provider configuration, and observation date because public weight hashes are unavailable.

**Reason:** Cloud embeddings/VLMs can be excellent price-performance challengers, but silent uploads and false reproducibility would violate the product’s privacy and evaluation goals. Local/deterministic tiers remain the default path.

## ADR-022 - Sensitive classification requires independent agreement

**Status:** Accepted

**Decision:** Sensitive-media triage keeps Apple system analysis and a pinned local ViT as separate evidence. A deterministic provider synthesizes a final result only when both return the same safe/unsafe decision. Disabled system policy, either model’s ambiguity, or disagreement escalates to non-cloud review. A third classifier is deferred until corpus error analysis demonstrates a distinct failure mode.

**Reason:** Chaining similar classifiers by confidence can amplify correlated errors and present false certainty. Explicit agreement plus abstention is safer, inspectable, and gives the evaluation harness a concrete false-negative/calibration target.

## ADR-023 - Provider updates create new releases without rewriting old ones

**Status:** Accepted

**Decision:** A model release pins the provider configuration hash present at its creation. Later provider-manifest changes require a new release version; reloading an old release manifest resolves against its stored provider hash rather than the provider’s current configuration.

**Reason:** Bootstrap must remain idempotent while benchmark history remains reproducible. A runner/configuration improvement must not make an old release silently mean new code or prevent restoring the registry.

## ADR-024 - Execution hardening precedes broad model expansion

**Status:** Accepted

**Decision:** M8.1 first hardens scan semantics, contracts, persistence, evidence scope, resource admission, complexity limits, worker recovery, and agent-output bounds. Broad model downloads and real-corpus enrichment begin only after the first usable hardening checkpoint passes on disposable data.

**Reason:** Model comparisons are misleading when process startup, full-result materialization, unsafe scans, swapping, partial writes, or unbounded algorithms dominate reliability and performance. A modest model on a sound substrate is more useful than a stronger model in a fragile pipeline.

## ADR-025 - Baseline indexing is one operation over durable incremental stages

**Status:** Accepted

**Decision:** The public baseline index composes catalog reconciliation, missing/changed SHA-256, applicable normalized thumbnails and deterministic dHash/pHash, relationship maintenance, and a final report. Internally each stage checkpoints independently. Scan generations distinguish complete, partial, failed, and cancelled traversal; only a complete traversal may mark unseen occurrences missing. Content reads use pre/post fingerprints, and cloud-placeholder hydration is always explicit.

**Reason:** Hashes and perceptual hashes are universal low-cost primitives, but coupling all work into one in-memory procedure would sacrifice resumption and incremental reuse. Scan-generation semantics prevent permission, cancellation, or iCloud failures from looking like mass deletion.

## ADR-026 - One writer and one resource governor control execution

**Status:** Accepted

**Decision:** Providers never write the canonical SQLite ledger. The engine claims work, computes outside a transaction, validates and rechecks input identity, then atomically commits artifact, vector, provenance, attempt, measurements, and terminal item state through one writer path. A resource governor admits eligible work by resource class, item/byte/memory/complexity budgets, observed peak use, and device pressure. Queues are bounded and expensive results are persisted continuously.

**Reason:** Graph independence does not imply that simultaneous model loads, decodes, disk streams, or writes are safe on a unified-memory Mac. Central admission and short completion transactions preserve responsiveness, eliminate partial evidence, and make recovery deterministic without introducing service architecture.

## ADR-027 - Contracts and completed evidence are immutable and language-neutral

**Status:** Accepted

**Decision:** Repository-owned JSON Schemas define every agent/provider process boundary. Python and Swift may use Pydantic/dataclasses or Codable internally, but must satisfy the same fixtures; SQL constraints remain the storage guard. Completed artifacts, workflow releases, and model releases are immutable. Byte-derived evidence may be content-scoped and reused across occurrences; path and organization context remains occurrence-scoped.

**Reason:** JSON without validation permits silent schema drift, and language-specific objects would couple the engine to a runtime. Immutable releases preserve reproducibility, while separating content from occurrence avoids repeated OCR and embeddings without erasing where a file lives.

## ADR-028 - Agent orchestration uses bounded RunSpecs and summary handles

**Status:** Accepted

**Decision:** An agent may submit one small versioned `RunSpec` naming roots, baseline profile, workflows, resource budget, hard limits, failure policy, and the stop-before-approval boundary. The engine compiles it into existing durable jobs and stable IDs; it does not implement a general DAG language. Agent-facing inspection returns bounded aggregates, cursors, representative samples, and artifact handles by default.

**Reason:** Codex should not manually drive every provider, but a general workflow runtime would be premature. Typed composition plus summary-first retrieval reduces tool calls and tokens while preserving exact provenance and drill-down access.

## ADR-029 - The ledger is operational memory; agents consume bounded views

**Status:** Accepted

**Decision:** The durable catalog, content identities, immutable evidence releases, and run history are the reusable memory for later agent sessions. Selected-root reconciliation precedes enrichment, unchanged evidence is reused, and only missing, changed, stale, failed, or audit-selected work is scheduled. Agent-facing APIs return bounded aggregates, facets, stable handles, cursors, and representative samples before raw rows or content. `RunSpec`, `QuerySpec`, and `OrganizationSpec` remain the typed composition surface; PFI will not add an arbitrary workflow DSL until measured use requires capabilities those contracts cannot safely express.

**Reason:** Reconstructing filesystem knowledge in each chat wastes disk I/O, local compute, cloud tokens, money, and context. Returning the entire manifest merely moves the overflow into the agent. Durable evidence plus summary-first targeted escalation makes the agent faster and more informed while preserving resource ceilings, exact provenance, and drill-down when uncertainty warrants it.

## ADR-030 - Document chunks are immutable source-bound vector evidence

**Status:** Accepted

**Decision:** Schema v16 represents document retrieval chunks as immutable rows
attached to an `embedding.text.segment` artifact. The source text remains only
in the current extraction/OCR artifact; chunk rows retain an ordinal, source
kind, character range, text digest, tokenizer count, and vector. The engine
alone validates and commits the bounded multi-vector result, rematerializes it
for exact duplicate content, and ranks the best segment back to a file without
returning copied text. Physical page identity is deferred.

**Reason:** Whole-document BGE inputs truncate long material, but storing a
second unbounded text corpus or exposing segments as independent files would
weaken provenance, privacy, and occurrence identity. Immutable source-bound
locators preserve reproducibility and bounded retrieval while keeping SQLite
and the existing file-selection/mutation boundary authoritative.

## ADR-032 - Direct cloud JSON is a disabled, text-only semantic-evidence lane

**Status:** Accepted — supersedes ADR-031

**Decision:** PFI may register direct cloud JSON candidates, but every bundled
candidate boots disabled and needs both explicit provider arming and a
per-command cloud-text opt-in. It accepts only engine-selected, byte-capped
source text segments and returns strict schema-validated semantic evidence:
grounded summaries, document type, taxonomy labels, entities, dates,
uncertainty, and segment citations. The engine pins provider/model/release,
prompt SHA-256, schema, taxonomy, source SHA, source locators, configuration,
usage, cost, latency, and normalized result; raw transport responses are not
retained. A provider cannot write SQLite, mutate a source, inspect paths,
accept images/files, use tools, browse, or authorize organization.

Cloud qualification is public-first, sequential, and cost-capped; a small
owner copy remains a separate later opt-in. Local BGE source chunks remain the
retrieval index in v1—cloud summaries are not embedded.

**Reason:** Semantic enrichment can add useful review material without
conflating text extraction/OCR, vector retrieval, and human organization
judgment. The two-key opt-in and narrow payload preserve the local-first
pipeline while making later provider/prompt comparison measurable and
reproducible.

## ADR-033 - Clustering is immutable derived evidence over a pinned selection

**Status:** Accepted

**Decision:** Schema v17 stores a completed cluster run only after all bounded
input collection, comparison, grouping, validation, and representative
selection succeeds. Every run pins an immutable selection and exact evidence
bindings; group IDs are run-local. SHA-256 identity, verified perceptual
relationships, compatible vector releases, filename tokens, and time may be
combined only as versioned late-fusion edge scores. The ledger retains compact
memberships, signal summaries, validations, exemplars, boundaries, and
interpretations, but never a dense similarity matrix or duplicate source
content. Completed run state and interpretations are append-only in SQLite.

Owner confirmation appends a higher-authority interpretation that references a
suggestion; it does not delete or turn that suggestion into a user correction.
Merge/split/exclude/relabel revisions create a derived run, and a reweight must
execute a separately pinned compatible rerun. A cluster may compile an ordinary
immutable selection for targeted enrichment or shadow planning, but never a
proposal approval or filesystem mutation.

**Reason:** Similarity is useful context, not filesystem truth. Pinning inputs
and preserving history make agent-guided grouping reproducible and auditable;
retaining the existing selection/proposal/capability boundary prevents a
plausible label or geometry score from acquiring operational authority.

## ADR-034 - SigLIP2 remains a measured candidate, not a default

**Status:** Accepted

**Decision:** The pinned SigLIP2 Base 224 local worker is retained as an
offline, bounded persistent-provider implementation, but is not registered as
the default visual release. Its first generated-corpus text-to-image evaluation
missed the declared retrieval gate. A future attempt requires a separately
approved qualification; it must not silently substitute deterministic hashes
or download a challenger.

**Reason:** Safe resource behavior is necessary but does not establish semantic
retrieval utility. The product requires both.

## ADR-035 - A case is the durable user-work spine, not a new authority

**Status:** Accepted

**Decision:** PFI will add a thin `case_id` layer that persists the owner's
objective, admitted roots, constraints, typed links to existing technical
objects, append-only events, unresolved review items, and an outcome receipt.
Cases reference rather than duplicate runs, jobs, searches, cluster views,
selections, proposals, capabilities, and transactions. Case state cannot
approve a proposal, mint a capability, or mutate the filesystem.

**Reason:** The ledger models technical execution durably but not the user's
ongoing piece of work. A compact case handle lets agents resume and report a
workflow without reconstructing it from conversation while preserving every
existing evidence and authority boundary.

## ADR-036 - Durable job items execute through temporary streaming batches

**Status:** Accepted

**Decision:** A job item remains one file/evidence obligation. The executor may
claim compatible ready items into bounded temporary batches, reuse one admitted
persistent worker per model release, validate results independently, commit
successful siblings together, and release downstream dependencies after each
microbatch. Directory traversal may overlap eligible enrichment, but only a
complete traversal may reconcile missing occurrences. The resource governor
controls concurrency; canonical writes and competing large model residency
remain serialized by default.

**Reason:** Per-item identity supplies precise provenance, retry, refusal, and
resume, while singleton claims and whole-stage barriers impose unnecessary
constant overhead. Temporary batching gains throughput without weakening the
ledger, single-writer discipline, bounded admission, or interruption safety.

## ADR-037 - The task façade and agent context are the agent-facing surface

**Status:** Accepted

**Decision:** Ordinary agent operation is task-oriented and case-driven. Agents
work through `pfi start / inspect / find / organize / review / apply / verify /
undo / resume` and the versioned agent contract (`pfi context`, `pfi
capabilities`, `pfi explain`); they do not author specs, carry internal
handles, or reconstruct the low-level state machine. The context envelope is
versioned, byte-bounded on its serialized output, summarizes before any
detail, and computes `next_actions` from actual case state — commands are
executable exactly as printed and never advertise unsupported operations.
Failures surface as stable error codes with safe messages and recovery
commands. Cases remain non-authorizing: mutation still requires an immutable
selection, an exact plan hash, live preflight, and a persisted single-use
capability minted from the owner's approval of that exact hash. Low-level
commands and the legacy skills remain as debugging surfaces behind
deprecation redirects. Probe hashes are never verified content identity
anywhere identity is asserted. Agent-quality claims must derive from black-box
subprocess traces and deterministic assertions; self-authored compliance
scores are not evidence.

**Reason:** Reconstructing the engine's workflow choreography in the agent's
context window wastes tokens on every run and invites protocol drift across
overlapping skills. Moving deterministic orchestration, state, and resumability
into the CLI keeps the agent's latitude over meaning while making the
agent-facing contract small, bounded, testable, and honest about what is
supported.
