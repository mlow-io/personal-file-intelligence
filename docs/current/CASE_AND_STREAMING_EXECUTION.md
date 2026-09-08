# Case Lifecycle and Streaming Execution Design

**Status:** Case v1, typed links/events, bounded root preview, streaming batch
execution, durable inspections, the review inbox, co-movement enforcement,
outcome receipts, and selective invalidation reporting are implemented
(schema v22, Milestones 7–9).

**Updated:** September 8, 2026

This note records two related gaps discovered during agent workflow review:

1. PFI executes safe durable work too serially to use whole-directory local
   enrichment efficiently.
2. PFI persists technical objects well, but does not yet persist the user's
   ongoing piece of work as one resumable case with inspections, questions,
   decisions, and outcomes.

The gaps are complementary. Streaming execution improves throughput. The case
lifecycle makes that execution understandable, resumable, and reviewable.
Neither changes the existing filesystem authority boundary.

## Target user workflow

```text
Case: objective, roots, constraints, requested modes
  -> bounded root preview and admission
  -> incremental discovery and identity
  -> streaming deterministic and model enrichment
  -> searches, clusters, inspections, and targeted escalation
  -> typed review inbox and owner decisions
  -> immutable selection and shadow organization proposal
  -> separately authorized transaction
  -> outcome and dependency-impact receipt
```

A case is a thin connective spine. It references existing immutable runs,
jobs, searches, selections, cluster views, proposals, and transactions. It
does not copy their state, become a second ledger, approve a proposal, or
implement a general workflow DAG.

## Case and admission contract

Case v1 should persist:

- an immutable `case_id`, creation time, owner objective, selected operating
  mode, and bounded constraints;
- proposed and admitted roots, including a pre-registration root preview;
- typed links to current durable roots, pipeline runs, jobs, selections,
  cluster runs, proposals, and transactions; later milestones add link types
  alongside durable inspections, decisions, capabilities, and outcome receipts;
- append-only case events and explicit supersession rather than rewritten
  history;
- status such as open, waiting-for-review, ready, completed, or abandoned,
  without treating status as mutation authority.

The pre-scan surface should provide a bounded directory/tree summary before
registration or expensive work: counts and bytes by type, notable depth and
fan-out, inaccessible or placeholder material, likely packages/sidecars, and
the proposed scope. A later live-versus-ledger summary should explain new,
changed, missing, stale, and reusable work. Tree previews are observations,
not catalog truth, until admitted and reconciled through the normal scanner.

## Streaming execution contract

Durable job items remain per-file evidence obligations. This preserves exact
attempt history, provenance, retry, refusal, and resume. A batch is only a
temporary execution envelope over compatible ready items.

```text
Directory discovery
        -> catalog microbatch commit
        -> changed/new files become hash-eligible
        -> per-file prerequisites become ready
        -> scheduler groups compatible ready items
        -> admitted provider batches execute
        -> independently validated results commit
        -> downstream work becomes ready immediately
```

Compatibility grouping must include provider release, evidence kind,
configuration, modality, and resource class. Admission must enforce combined
item, source-byte, decoded-size, vector/output, memory, runtime, and complexity
ceilings. A successful batch may commit in one short transaction while every
item retains an independent attempt and terminal state; one failed item must
not invalidate successful siblings.

Useful overlap includes discovery with hashing of committed items, extraction
with visual inference, lightweight metadata work with one admitted model, and
result persistence with the next provider batch. The resource governor, not a
fixed global stage order, decides concurrency. Two large GPU-heavy models,
canonical SQLite writes, final disappearance reconciliation, and any global
analysis requiring a complete snapshot remain serialized by default.

The executor should:

- claim up to a bounded number of compatible ready job items;
- perform batched claims, attempt creation, and result commits without losing
  per-item durability;
- keep one persistent worker per admitted model release across compatible
  jobs in the same executor session;
- release downstream dependencies after each committed microbatch;
- apply backpressure and pause safely under host pressure;
- retry only failed or interrupted items;
- preserve all completed progress on cancellation or process exit; and
- defer missing-file reconciliation until directory traversal completes.

The first implementation should measure rather than prematurely optimize JSON
vector transport or add a vector service. Whole-stage barriers, singleton
claiming/dispatch, repeated worker lifecycle, per-item database round trips,
and coverage lookup cost are the immediate measured bottlenecks.

## Inspection and review lifecycle

Manual or agent-directed inspection must be durable when it contributes to a
decision. An `InspectionAttempt` should record the subject handles, reason,
tool and version, bounded arguments, pages/frames/ranges inspected, outcome,
failures and fallbacks, actor/model provenance, and a final source-identity
recheck. It stores references and compact findings, not uncontrolled copies of
source content.

A case-scoped review inbox should unify typed unresolved work such as:

- ambiguous cluster membership or competing labels;
- missing, failed, or conflicting evidence;
- proposed split, merge, exclusion, or targeted enrichment;
- compound-file uncertainty;
- organization choices and proposal exceptions; and
- owner confirmation requested by a policy.

Review items may be resolved, deferred, superseded, or dismissed with an
attributable decision. They are not approvals and cannot mint capabilities.
The agent may autonomously add suggestions, inspections, enrichment requests,
and review items within declared limits; the normal proposal/capability path
still controls filesystem mutation.

## Compound-file and co-movement safety

PFI must model logical co-movement units for resources whose meaning or
usability depends on staying together, including RAW/JPEG pairs, Live Photo
image/video pairs, XMP sidecars, media/subtitle pairs, application bundles,
and attachment directories.

Relationships alone are insufficient. The organization compiler and live
preflight must either expand a proposed action to the complete verified unit,
request review for an ambiguous unit, or refuse the partial action. A policy
may explicitly permit separation only through a reviewed, versioned decision.
This enforcement is required before a real organization pilot.

## Outcome and impact receipt

Every completed or stopped case should expose a bounded receipt containing:

- the original objective and whether it was satisfied;
- work completed, reused, refused, failed, or still unresolved;
- source changes actually observed or performed;
- affected evidence, searches, selections, clusters, rules, and proposals;
- dependent views now stale and their recomputation options;
- transaction, recovery, and undo handles where applicable; and
- measured reuse, context reduction, provider loads, resource use, and time.

New evidence marks dependent derived views stale; it never silently deletes or
replaces their history. `impact-report` derives that state from explicit
file/artifact handles, immutable selection snapshots, declared QuerySpec
dependencies, and pinned cluster-vector inputs. It reports related views as
current or stale without writing an alternate dependency graph. The only
refresh surface is `impact-recompute` for one named selection, cluster run,
rule, or proposal; it creates the normal next immutable record and never
walks downstream dependents.

## Delivery order and gates

1. Add minimal Case v1, typed links/events, and bounded root preview.
   (Delivered as schema v18 in Milestone 7.)
2. Add the streaming batch executor and make RunSpecs attach to a case.
3. Add durable inspection attempts and the case review inbox.
4. Enforce verified co-movement units in proposal compilation and preflight.
5. Add outcome/dependency-impact receipts and selective invalidation reporting.
6. Re-run local visual qualification through the ordinary executor, then run
   the mixed fixture and owner pilot.
7. Keep cloud/API, read-only MCP, UI, and autonomous mutation deferred.

Acceptance requires a disposable whole-directory case to discover files,
begin eligible enrichment before traversal finishes, use bounded provider
batches without repeated per-item model loads, survive interruption, resume by
`case_id`, present unresolved review work, compile only safe co-movement-aware
shadow actions, and finish with a bounded receipt proving whether source files
changed.
