# Contributor and Agent Guide

Personal File Intelligence Kit (PFI) is a headless, local-first file-intelligence engine. This file is the working guide for human contributors and coding agents.

## Where to read first

- `README.md` - overview, safety model, quickstart
- `docs/ARCHITECTURE.md` - canonical design: resources, scanning, contracts, persistence, orchestration
- `docs/current/NORTH_STAR.md` - product purpose and boundaries
- `docs/current/DECISIONS.md` - append-only architecture decision ledger
- `docs/ROADMAP.md` - what is implemented, planned, deferred, and out of scope
- `CHANGELOG.md` - implementation history

Update `CHANGELOG.md` at coherent milestones, not after every command. Add or supersede an ADR only when an architectural invariant or an expensive-to-reverse contract changes.

## Invariants

- The core stays headless; no UI or network service is a prerequisite for pipeline work.
- SQLite is the canonical ledger. Model outputs are versioned evidence, never filesystem truth.
- Work admission is resource-bounded; dependency eligibility alone never grants unbounded parallelism.
- Providers return validated results to the engine and never write the canonical ledger directly.
- Skills and agents call `bin/pfi`; they do not maintain private manifests.
- Search and enrichment are read-only.
- Organization begins from an immutable selection snapshot.
- No raw delete or overwrite command exists.
- A proposal must pass preflight, and execution requires a persisted single-use capability bound to its exact plan, effects, actor, root, limits, and expiration.
- Execution is journaled before mutation and can be undone while destinations remain unchanged.
- Provider-specific model objects never enter proposal or transaction schemas.

Agents must never bypass proposal, preflight, exact-hash approval, the transaction journal, or undo checks with raw shell mutation. The canonical operating protocol for agents is `skills/pfi/SKILL.md`.

## Commands

```sh
bin/pfi --help
PYTHONPATH=src python3 -m pytest -q
```

Use a disposable directory for any mutation test. Never point organization commands at Desktop, Documents, or another directory you care about. Keep real ledgers, evidence exports, and evaluation manifests built from private files outside the repository (`out/`, `state/`, and `trash/` are git-ignored for this reason).
