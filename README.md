# Personal File Intelligence Kit

A rapid, headless personal file-intelligence engine for Codex, Claude, scripts, and a future RoteOrganizerMac adapter.

The headless, Codex-operated M11 clustering and interpretation foundation is
implemented on `m9-coreml-runtime-qualification`. The reusable v0.2 foundation
remains on `main` at `35f7bc5`; see the [active plan](docs/current/PLAN.md),
[status](docs/current/STATUS.md), and canonical [architecture](docs/ARCHITECTURE.md).

`PLAN.md` is the only active implementation checklist. Git history and the changelog preserve completed milestone detail.

The kit maintains one SQLite ledger containing file identity, content hashes, extracted text, model evidence, embeddings, jobs, immutable selections, proposals, transaction journals, and undo state. Agents call the JSON-first `pfi` CLI through workflow skills. They do not move files directly.

## What works now

- Incremental directory inventory with best-effort rename continuity
- Optional SHA-256 content identity and exact-duplicate foundations
- One resumable `pfi index` operation with durable catalog, hash, media, relationship, and summary stages
- Text extraction for plain text, PDF, and DOCX
- SQLite FTS5 lexical/path search
- Exact-duplicate reports after hashing
- Versioned JSONL evidence import from owner-directed agents, human review, or local scripts
- Optional Sentence Transformers embeddings on MPS with brute-force semantic search
- Configurable multi-tier Hugging Face image-safety escalation on MPS
- Immutable saved selections
- Hashed organization proposals
- Preflight, no-overwrite same-root moves, operation journal, and verified undo
- Five related Codex/Claude skills sharing the same engine and ledger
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
- Repository-owned JSON Schemas shared by Python, Swift, command, review, evaluation, query, organization, and RunSpec boundaries
- Immutable provider/workflow releases, atomic append-only evidence completion, and duplicate-byte evidence reuse
- Interactive/balanced/overnight resource admission with decode, memory, output, and complexity ceilings
- A supervised persistent JSONL worker protocol and lightweight no-download fixture
- Bounded multi-root `runspec-run` orchestration plus cursor/byte-bounded `summary` inspection
- Fully offline persistent BGE Small and EmbeddingGemma workers with pinned preprocessing contracts
- Root-relative hash-pinned retrieval evaluation imported into the canonical ledger
- Release-specific vector ranking with persisted quality, latency, memory, throughput, storage, and privacy measurements
- Bounded immutable cluster runs, interpretations, derived revisions, and cluster-backed selections that retain the ordinary shadow-planning and approval boundary

There is deliberately no raw delete command, overwrite mode, autonomous purge, cross-volume move, whole-Mac scan, direct cloud provider, or UI.

## Start on disposable data

The hardened baseline and generic enrichment runtime are usable on disposable or deliberately bounded roots. Exercise the current surface with:

```sh
cd ~/personal-file-intelligence
mkdir -p /tmp/pfi-demo
printf 'Example receipt' > /tmp/pfi-demo/receipt.txt
export PFI_STATE_DIR=/tmp/pfi-state
bin/pfi init
bin/pfi index /tmp/pfi-demo
bin/pfi extract-text --root /tmp/pfi-demo
bin/pfi search receipt --root /tmp/pfi-demo --save-selection
bin/pfi summary duplicates --root /tmp/pfi-demo
bin/pfi doctor
```

The index result contains a stable `run_id`. Inspect it with `bin/pfi run-show RUN_ID`; after interruption, resume the immutable run with `bin/pfi index --resume RUN_ID`. The default `local_only` hydration policy does not deliberately download cloud placeholders.

Run the complete generated release-candidate lifecycle—baseline, reuse, enrichment, search, selection, reviewed proposal/capability, move, undo, limits, and diagnostics—without touching personal data:

```sh
scripts/rc_demo.py
```

Add `--keep` only when you want to inspect the generated temporary workspace afterward.

Reproduce the repository-safe M9 text qualification from a fresh ledger with already-cached model weights:

```sh
qualification_state=$(mktemp -d /tmp/pfi-m9-qualification.XXXXXX)
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 scripts/m9_text_qualification.py \
  --state-dir "$qualification_state" \
  --report docs/evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md
```

Mutation is deliberately a separate step. After reviewing `proposal-show` and `proposal-preflight`, persist the exact authority and then execute it:

```sh
bin/pfi approval-create PROPOSAL_ID --plan-hash PLAN_HASH --effect move --actor human
bin/pfi proposal-apply PROPOSAL_ID --approval APPROVAL_ID --actor human
```

Use `--effect copy` or `--effect quarantine` only when the reviewed plan contains those effects. Approvals expire, are single-use, and are bounded to the plan root, item count, and byte count.

Agents and humans normally use the task-oriented surface instead of these primitives: `pfi start`, `pfi inspect`, `pfi find`, `pfi organize`, `pfi review`, `pfi apply --approved-plan HASH --actor OWNER`, `pfi verify`, `pfi undo`, and `pfi context`/`pfi capabilities`/`pfi explain` for bounded, versioned agent context. See the installed `pfi` skill for the operating protocol; the five legacy `pfi-*-files` skills redirect to it.

Install or refresh the repository-backed skills without duplicating them:

```sh
python3 scripts/install_skills.py
```

## Optional local ML

Create a virtual environment before installing the larger ML stack:

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[ml,dev]'
.venv/bin/pfi embed-text --root /path/to/bounded-root --model MODEL_ID --device mps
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
- [Canonical architecture](docs/ARCHITECTURE.md) ([PDF](docs/ARCHITECTURE.pdf))
- [Immediate quick start](docs/QUICKSTART.md)
- [Active release-candidate plan](docs/current/PLAN.md)
- [Build status ledger](docs/current/STATUS.md)
- [Release-candidate acceptance record](docs/current/ACCEPTANCE.md)
- [Local model inventory](docs/current/LOCAL_MODEL_INVENTORY.md)
- [Architecture decisions](docs/current/DECISIONS.md)
- [Changelog](CHANGELOG.md)
- [Retired M8 design RFC](docs/archive/M8_EXECUTION_HARDENING.md)
- [What MediaVault added](docs/MEDIAVAULT-DELTA.md)
- [Evidence contract](docs/EVIDENCE-CONTRACT.md)
- [Typed spec contracts](docs/SPEC-CONTRACTS.md)
- [Transaction and capability contract](docs/TRANSACTIONS.md)
- [Provider add-ins](docs/PROVIDERS.md)
- [Roadmap and current limits](docs/ROADMAP.md)
