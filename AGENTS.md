# Personal File Intelligence Kit

This repository is the rapid headless companion to RoteOrganizerMac. It is a personal tool and experimental proving ground, not a second product authority.

## Invariants

- SQLite is the canonical ledger. Model outputs are versioned evidence, never filesystem truth.
- Skills and agents call `bin/pfi`; they do not maintain private manifests.
- Search and enrichment are read-only.
- Organization begins from an immutable selection snapshot.
- No raw delete or overwrite command exists.
- A proposal must pass preflight and its exact plan hash must be supplied to apply it.
- Execution is journaled before mutation and can be undone when destinations remain unchanged.
- Provider-specific model objects never enter proposal or transaction schemas.

## Commands

```sh
bin/pfi --help
python3 -m pytest
```

Use a disposable directory for mutation tests. Do not test organization commands against Desktop or another valuable directory.

