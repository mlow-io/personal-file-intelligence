# Personal File Intelligence Kit

A rapid, headless personal file-intelligence engine for Codex, Claude, scripts, and a future RoteOrganizerMac adapter.

Current development is on the headless, Codex-operated M8 Pipeline Lab branch. The completed v0.2 foundation remains on `main` at `35f7bc5`; see the [current phase declaration](docs/current/PHASE.md).

M8 progress and blocked dependencies are tracked in the [implementation ledger](docs/current/M8_IMPLEMENTATION.md).

The kit maintains one SQLite ledger containing file identity, content hashes, extracted text, model evidence, embeddings, jobs, immutable selections, proposals, transaction journals, and undo state. Agents call the JSON-first `pfi` CLI through workflow skills. They do not move files directly.

## What works now

- Incremental directory inventory with best-effort rename continuity
- Optional SHA-256 content identity and exact-duplicate foundations
- Text extraction for plain text, PDF, and DOCX
- SQLite FTS5 lexical/path search
- Exact-duplicate reports after hashing
- Versioned JSONL evidence import from any agent, VLM, or script
- Optional Sentence Transformers embeddings on MPS with brute-force semantic search
- Configurable multi-tier Hugging Face image-safety escalation on MPS
- Immutable saved selections
- Hashed organization proposals
- Preflight, no-overwrite same-root moves, operation journal, and verified undo
- Four related Codex/Claude skills sharing the same engine and ledger
- Ordered ledger migrations, integrity diagnostics, verified backups, portable exports, and FTS repair
- Workflow evidence requirements with missing/stale/failed/low-confidence coverage reports
- Provenance edges, non-destructive user corrections, versioned taxonomies, and typed relationships
- Registered local/command/external providers with per-item attempts, expiring leases, resume, cancel, and confidence-based escalation
- Typed QuerySpec and OrganizationSpec compilers, immutable selection refresh diffs, saved rules, and mutation-free shadow runs
- Move, verified copy, and private quarantine plans protected by root locks and expiring plan-bound capabilities
- Immutable evaluation sets/model releases with classification, retrieval, OCR, calibration, latency, memory, token, cost, upload, and escalation metrics
- EXIF-normalized thumbnails, deterministic dHash/pHash, and inferred near-duplicate relationships
- Native Swift Apple Vision structured OCR with a legacy fallback
- Dependency-aware evidence pipelines and artifact-bound vectors
- Lazy, revision-pinned Nomic text and SigLIP2 visual/text embedding candidates with vector search

There is deliberately no raw delete command, overwrite mode, autonomous purge, cross-volume move, whole-Mac scan, or UI.

## Start using it

```sh
cd ~/personal-file-intelligence
bin/pfi init
bin/pfi bootstrap
bin/pfi scan "$HOME/Desktop" --hash
bin/pfi extract-text --root "$HOME/Desktop"
bin/pfi search "receipt" --root "$HOME/Desktop" --save-selection
bin/pfi doctor
bin/pfi ledger-backup
bin/pfi workflow-load config/workflows/basic-document-organization.json
bin/pfi taxonomy-load config/taxonomies/personal-documents.v1.json
bin/pfi evidence-coverage basic-document-organization --root "$HOME/Desktop"
bin/pfi provider-load config/providers/native-text.json
bin/pfi provider-load config/providers/agent-review.json
bin/pfi policy-load config/policies/personal-default.v1.json
bin/pfi query-run examples/query-spec.example.json
bin/pfi organization-compile examples/organization-spec.example.json --shadow
```

Mutation is deliberately a separate step. After reviewing `proposal-show` and `proposal-preflight`, persist the exact authority and then execute it:

```sh
bin/pfi approval-create PROPOSAL_ID --plan-hash PLAN_HASH --effect move --actor human
bin/pfi proposal-apply PROPOSAL_ID --approval APPROVAL_ID --actor human
```

Use `--effect copy` or `--effect quarantine` only when the reviewed plan contains those effects. Approvals expire, are single-use, and are bounded to the plan root, item count, and byte count.

Use the returned selection ID to inspect evidence or prepare a proposal. See the installed `pfi-*` skills for the complete agent workflows.

Install or refresh the repository-backed skills without duplicating them:

```sh
python3 scripts/install_skills.py
```

For a disposable first trial:

```sh
mkdir -p /tmp/pfi-demo
printf 'Example receipt' > /tmp/pfi-demo/receipt.txt
PFI_STATE_DIR=/tmp/pfi-state bin/pfi scan /tmp/pfi-demo --hash
PFI_STATE_DIR=/tmp/pfi-state bin/pfi extract-text --root /tmp/pfi-demo
PFI_STATE_DIR=/tmp/pfi-state bin/pfi search receipt --root /tmp/pfi-demo --save-selection
```

## Optional local ML

Create a virtual environment before installing the larger ML stack:

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[ml,dev]'
.venv/bin/pfi embed-text --root "$HOME/Desktop" --model MODEL_ID --device mps
```

The sensitive-media configuration intentionally contains placeholders. Model choice, labels, calibration, and false-negative tolerance must be benchmarked rather than hidden in the architecture.

## Agent boundary

```text
Codex / Claude / another agent
            │
       workflow skill
            │
       JSON-first CLI
            │
  SQLite ledger + policies
      │          │
 evidence      proposals
 workers       transactions
```

The future Rote integration should call the same domain contracts or import the ledger data. It should not copy these skills' business logic into another manifest.

## Documentation

- [North Star](docs/current/NORTH_STAR.md)
- [Current phase and branch demarcation](docs/current/PHASE.md)
- [Immediate quick start](docs/QUICKSTART.md)
- [Active build plan](docs/current/PLAN.md)
- [Build status ledger](docs/current/STATUS.md)
- [Architecture decisions](docs/current/DECISIONS.md)
- [Changelog](CHANGELOG.md)
- [Architecture](docs/ARCHITECTURE.md)
- [What MediaVault added](docs/MEDIAVAULT-DELTA.md)
- [Evidence contract](docs/EVIDENCE-CONTRACT.md)
- [Typed spec contracts](docs/SPEC-CONTRACTS.md)
- [Transaction and capability contract](docs/TRANSACTIONS.md)
- [Provider add-ins](docs/PROVIDERS.md)
- [Roadmap and current limits](docs/ROADMAP.md)
