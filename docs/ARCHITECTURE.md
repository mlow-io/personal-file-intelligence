# Architecture

## Purpose

This repository is the smallest useful implementation of the shared RoteOrganizerMac and MediaVault architecture. It optimizes for personal use through agents before investing in a native UI.

## Authority order

1. SQLite ledger and transaction state
2. Immutable selection and proposal contracts
3. Versioned evidence artifacts
4. Model or agent explanations

The filesystem remains the byte source. A model result never silently becomes file state.

## Layers

```text
Skills: index | enrich | search | organize
                    ↓
JSON CLI and stable IDs
                    ↓
Search | evidence | selection | plan | transaction services
                    ↓
SQLite: roots, files, content, artifacts, vectors, jobs,
        selections, proposals, operations, audit events
                    ↓
Selected filesystem roots
```

## Identity

- `file_id` is the durable application identity.
- `(device, inode)` provides best-effort rename continuity on the same volume.
- `relative_path` is a location, not identity.
- SHA-256 is byte-content identity.
- Evidence keys include provider, model, version, configuration hash, and input hash.

This v0.1 does not yet provide the full media `asset → resources → objects → source occurrences` graph. That belongs in the managed-vault extension.

## Ledger lifecycle

The database advances through contiguous, forward-only migrations recorded in `schema_migrations`. Opening a newer ledger with older code is refused. Maintenance is part of the product contract:

- `doctor` checks canonical tables, derived FTS state, interrupted work, referenced paths, and lightweight file drift.
- `ledger-backup` uses SQLite's online backup API, verifies integrity, hashes the result, and records it.
- `ledger-export` emits portable JSON while deliberately omitting binary vector payloads.
- `rebuild-fts` reconstructs the derived text index from canonical file and artifact records.

Backups and exports are recovery tools, not alternate authorities.

## Evidence knowledge layer

A workflow declares evidence requirements independently of a particular worker. Coverage compares each active file with those requirements using applicability, input identity, artifact status, age, confidence, and optional provider constraints. This produces an explicit work queue precursor rather than treating “some metadata exists” as readiness.

User corrections are a separate authority layer and preserve the model record they override. Taxonomies are immutable by name and version. Relationships retain type, authority, provider/model version, confidence, review status, payload, and optional supporting artifact. Exact and inferred claims therefore cannot be accidentally conflated.

## Resumable execution and providers

Coverage needs become durable `job_items`; each processing attempt records its provider, worker, tier, request, result or error, and time. A worker claims one item with an expiring lease. Completed items are never repeated when the job resumes, while an expired lease can be explicitly returned to the queue.

Providers advertise capabilities and use one of three adapters:

- `builtin-text` for the bundled deterministic extractors.
- `command-json` for a trusted local executable receiving one JSON request on standard input and returning one evidence result.
- `external-agent` for bounded work exported to Codex, Claude, a VLM, or another reviewer and later imported as JSONL.

Versioned escalation policies choose eligible providers by evidence kind and advance on ambiguity, low confidence, or exhausted retries. Cost and privacy labels remain declared policy data; later schedulers can enforce budgets without changing evidence identity.

## Typed intent compiler

Agents translate niche natural-language requests into versioned data contracts; they do not assemble filesystem calls. `QuerySpec` evaluates explicit include/exclude predicates over paths, metadata, current evidence, corrections, and relationships. The resulting immutable selection is reused when both the normalized spec and filesystem snapshot are unchanged. A changed result creates a new selection and an inspectable added/removed diff.

`OrganizationSpec` applies ordered destination rules to one selection with explicit ambiguity and unmatched policies. The compiler preserves the selection snapshot's expected file identity and produces the same plan hash for unchanged input. Saved rules bind both specs; shadow runs persist projected action diffs but never create a proposal or mutate files.

## Mutation capabilities and recovery

Mutation has four separate gates: an immutable selection, an exact plan, live preflight, and a persisted capability. The capability is single-use and binds proposal, plan hash, actor, effects, root, maximum items/bytes, and expiration. Execution atomically consumes it while acquiring a root mutation lock and journaling every intended operation before the first filesystem call.

Moves stay inside the registered root. Copies are hashed after writing and cataloged as new file identities. Quarantine uses an engine-controlled private state directory; cross-volume quarantine copies are verified before the source is removed. Undo rechecks destination metadata and SHA-256 before restoring a move/quarantine or removing only the copy created by that transaction. Partial state retains a root lock and exposes filesystem facts through `transaction-recovery`.

## Agent tools

The CLI follows the useful parts of Rote's tool contract:

- compact JSON
- stable handles
- read-heavy inspection
- `NeedMoreContext` represented operationally as missing evidence or an ambiguous selection
- model-generated proposals rather than model-executed mutations
- exact plan-hash approval

## Safety

Search, hashing, extraction, embeddings, and classification are non-mutating. Organization is limited to same-root moves, refuses overwrite, journals intent before mutation, revalidates file identity, and supports undo only when the moved destination remains unchanged.
