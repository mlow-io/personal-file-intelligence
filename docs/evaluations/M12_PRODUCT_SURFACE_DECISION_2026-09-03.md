# M12 Product-surface decision — 2026-09-03

**Status:** Decided; no client implementation is authorized by this record.

## Decision

Choose a **read-only MCP adapter** as PFI's first product surface. Its first
implementation sequence is a narrow adapter over existing, bounded CLI
inspection results; it is not a new engine, a database API, or an approval
surface. A native review client remains the next candidate only after
owner-reviewed visual decisions demonstrate that a human visual workflow is
the limiting step.

## Evidence

- The implemented operating path is Codex/Claude → four repository skills →
  `bin/pfi`; the skills already prescribe bounded, stable-handle inspection.
  The CLI supplies compact JSON, cursor/byte-bounded summaries, typed search
  and proposal inspection, and recovery inspection.
- The complete M10 proof is a public disposable document workflow. It proves
  agent-led evidence selection, proposal review, approval, execution, and
  undo, but does not establish a real owner archive or a human visual-review
  bottleneck.
- M11 has only the transient pHash/dHash candidate foundation. Visual
  retrieval, page-level work, sensitive-media calibration, video, and
  owner-reviewed quality are deliberately deferred. There is therefore no
  evidence that a native visual client would expose a proven workflow better
  than the existing agent path.

The sources of record are [`../current/STATUS.md`](../current/STATUS.md),
[`../current/PLAN.md`](../current/PLAN.md),
[`../ROADMAP.md`](../ROADMAP.md), and the CLI/skill boundary described in
[`../ARCHITECTURE.md`](../ARCHITECTURE.md).

## Bounded next sequence

1. Specify and test a one-to-one, read-only mapping for existing inspection
   operations: bounded summaries, run/job/selection/evidence/provenance and
   relationship inspection, lexical/vector search without saved selections,
   proposal/preflight/recovery inspection, and diagnostics/listing views.
2. Implement that mapping only after a separately authorized gate. It must
   call the engine/CLI boundary rather than SQLite, preserve output bounds and
   stable handles, and return errors/truncation without inventing state.
3. Measure whether agent sessions can complete proven inspection and planning
   workflows with fewer manual CLI handoffs while retaining the same results.
   Reconsider a native review client only after a bounded owner review records
   repeated visual decisions, their latency, and why the adapter cannot serve
   them.

## Exclusions

This milestone creates no MCP server, UI, menu-bar client, SwiftUI code,
schema, provider, model, or SQLite change. The first adapter must not expose
indexing, hashing, extraction, job/evaluation execution, registry writes,
selection creation, evidence import, corrections, proposal creation,
approvals, apply, undo, or any direct ledger write. It does not replace the
four skills or authorize a managed vault, commercial packaging, private-root
access, or broad visual work.

## Success gate for the later implementation

The read-only adapter gate passes only when each exposed operation has an
existing CLI-equivalent result and contract test; output remains bounded and
cursor-safe; the adapter performs no SQLite or filesystem mutation; direct
database access is absent; and an agent can inspect a durable run, selection,
evidence state, and proposal/recovery state without losing the existing
capability and approval boundary. A native client is not in scope for that
gate.

## Architecture-record disposition

No ADR is added. This selects the next investigation/implementation sequence
without changing a durable engine invariant or an expensive-to-reverse
contract; the existing SQLite authority and mutation-boundary ADRs remain in
force.
