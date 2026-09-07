# Personal File Intelligence Kit

This repository is the rapid headless companion to RoteOrganizerMac. It is a personal tool and experimental proving ground, not a second product authority.

## Durable Project State

Read these before substantial work:

- `docs/current/NORTH_STAR.md` - product purpose, boundaries, and end state
- `docs/ARCHITECTURE.md` - canonical implemented resource, scan, contract, persistence, and orchestration design
- `docs/current/PLAN.md` - the only active implementation checklist and acceptance criteria
- `docs/current/STATUS.md` - current cursor, completed work, validation, and known risks
- `docs/current/DECISIONS.md` - append-only architecture decision ledger
- `docs/ROADMAP.md` - phased product and engineering direction beyond the active plan
- `CHANGELOG.md` - user-visible implementation history

Update `STATUS.md` and `CHANGELOG.md` at coherent implementation milestones, not after every command. Add or supersede an ADR only when an architectural invariant or expensive-to-reverse contract changes.

## Invariants

- Remain headless and Codex-operated through M9; do not introduce MCP or SwiftUI as a prerequisite for pipeline work.
- SQLite is the canonical ledger. Model outputs are versioned evidence, never filesystem truth.
- Work admission is resource-bounded; dependency eligibility alone never grants unbounded parallelism.
- Providers return validated results to the engine and never write the canonical ledger directly.
- Skills and agents call `bin/pfi`; they do not maintain private manifests.
- Search and enrichment are read-only.
- Organization begins from an immutable selection snapshot.
- No raw delete or overwrite command exists.
- A proposal must pass preflight and execution requires a persisted single-use capability bound to its exact plan, effects, actor, root, limits, and expiration.
- Execution is journaled before mutation and can be undone when destinations remain unchanged.
- Provider-specific model objects never enter proposal or transaction schemas.

## Commands

```sh
bin/pfi --help
python3 -m pytest
```

Use a disposable directory for mutation tests. Do not test organization commands against Desktop or another valuable directory.

## Codex-only instructions

If you are OpenAI Codex, read and follow `CODEX.md` in the repository root in addition to these shared instructions.

If you are Google Antigravity / Gemini or another agent, ignore this Codex-only section. `CODEX.md` is not your instruction file.
