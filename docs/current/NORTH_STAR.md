# Personal File Intelligence Kit - North Star

**Status:** Canonical product and architecture contract  
**Started:** August 25, 2026  
**Primary user:** A single Mac owner using Codex, Claude, scripts, and eventually RoteOrganizerMac

## Current operating strategy

PFI remains headless and Codex-operated. The primary agent surface is the
task-oriented, case-driven CLI (M14): one canonical skill over `pfi start /
inspect / find / organize / review / apply / verify / undo / resume`, with
`pfi context` supplying bounded, versioned state and computed next actions.
Low-level commands remain the engine's debugging surface. Cached local models
and deterministic components plug into the same provider contracts. A separate
public-first cloud semantic-evidence qualification may enrich later review from
bounded text chunks; it does not add a client. M12's read-only MCP adapter
remains the selected first non-CLI client sequence. See `PLAN.md` for the
active gate, `STATUS.md` for current evidence, `../ROADMAP.md` for phased
direction, and `../ARCHITECTURE.md` for the canonical technical design.

## Objective

Build a local, persistent intelligence and transaction layer for selected personal files. It should let an agent understand what the system already knows, request only missing evidence, find files through several evidence types, convert intent into inspectable rules, and perform only approved, recoverable operations.

The system is not an autonomous shell wrapper. It is a durable substrate that makes any capable agent faster, cheaper, more consistent, and safer.

## Product promise

> Index selected files once, accumulate attributable evidence, search and classify them repeatedly, and turn reviewed selections into deterministic, recoverable organization transactions.

## End-state architecture

```text
Selected roots and managed import sources
                  ↓
        Identity and reconciliation
                  ↓
        Canonical SQLite ledger
          ├─ files and content
          ├─ observations and evidence
          ├─ taxonomies and relationships
          ├─ jobs, attempts, and providers
          ├─ queries, selections, and rules
          └─ proposals, approvals, and transactions
                  ↓
     Policy-driven evidence escalation
                  ↓
   Hybrid retrieval and intent compilation
                  ↓
      CLI · Skills · MCP · Native UI
```

## Authority order

1. Filesystem observations and verified transaction state
2. Canonical ledger records and explicit user corrections
3. Typed policy, query, selection, rule, and proposal contracts
4. Versioned derived evidence and calibrated relationships
5. Agent or model narrative

## Non-negotiable invariants

- Path is location, not identity. File identity and byte-content identity remain distinct.
- Missing, failed, stale, inapplicable, and absent evidence are different states.
- Every derived artifact records provider, model, version, configuration, inputs, and time.
- Models produce evidence, questions, explanations, and proposals; they do not acquire raw mutation authority.
- Organization begins from an immutable selection snapshot.
- Approval is bound to an exact plan, scope, allowed effects, limits, actor, and expiration.
- No unjournaled mutation, silent overwrite, or raw permanent deletion.
- Jobs survive process exits and expose item-level progress and failure.
- Baseline indexing is incremental, checkpointed, and safe under incomplete scans or changing files.
- Work is bounded by item, byte, memory, and complexity budgets; eligible tasks are not automatically parallel tasks.
- Providers cannot write the canonical ledger; validated results enter through one engine-owned persistence path.
- Optional cloud evidence is explicit, text-only, source-bound, and
  non-authoritative; it never grants organization or filesystem authority.
- Skills, CLI, MCP, and a future native UI share one engine and ledger.
- Platform and model components remain replaceable when their contracts are satisfied.

## Operating modes

### Referenced-root mode

Files remain in user-controlled folders. The system indexes and safely reorganizes them. This is the current product mode.

### Managed-vault mode

Imported originals enter protected content-addressed storage. Logical assets, resources, collections, relationships, and generated views become the organizational layer. This is the future MediaVault extension, not a requirement for ordinary Desktop organization.

## Immediate success condition

By the end of the current build horizon, a user or agent can:

1. Register and reconcile one bounded directory through a resumable baseline index.
2. Determine which evidence is current, missing, failed, or stale for a workflow.
3. Queue and resume enrichment through registered providers.
4. Search lexical, metadata, evidence, and optional semantic signals.
5. Record classifications and relationships with provenance.
6. Compile a typed organization rule against an immutable selection.
7. Preview and preflight move, copy, or quarantine effects.
8. Apply an explicitly approved plan, inspect recovery state, and undo it.
9. Use the same operations from Codex and Claude skills.
10. Audit what happened without relying on conversation history.
11. Remain responsive and retain completed progress when a scan, provider, or agent session is interrupted.

## Explicit non-goals for this horizon

- Whole-Mac unattended indexing
- A full native UI
- Permanent purge
- Automatic Photos-library mutation
- Server-scale vector infrastructure
- Provider-specific agent frameworks as canonical state
- One skill or database per model
- Perfect understanding of every format
