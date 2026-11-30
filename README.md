# Personal File Intelligence Kit

A local, agent-operable file intelligence engine. One SQLite ledger holds file identity, content hashes, extracted text, model evidence, embeddings, jobs, immutable selections, proposals, transaction journals, and undo state. A JSON-first `pfi` CLI exposes it to coding agents (Codex, Claude), scripts, and humans.

The core design rule: **agents never move files directly.** Every change flows through

```
selection  ->  proposal  ->  journaled execution  ->  verified undo
(immutable)    (hashed)      (single-use capability)
```

Skills in [`skills/`](skills/) teach an agent the protocol; the CLI, not the agent, holds mutation authority.

## Safety model

- **No delete, no overwrite.** There is no raw delete command or overwrite mode. Removal means a move to a quarantine or the native macOS Trash, and it is undoable.
- **Plan-bound capabilities.** Execution needs a persisted, single-use, expiring capability bound to the proposal's exact plan hash, effects, actor, root, item count, and byte count. Approving a different hash mints nothing.
- **Root locks.** Roots are explicit and disjoint (nested roots are refused). A mutation holds a lock on its root, and a partially failed transaction keeps it until reviewed. Symlinks are never followed and iCloud placeholders are never downloaded.
- **Journal first, verify after.** Every operation is journaled before it runs. Undo is verified and refuses if a destination changed since execution.
- **Evidence is advisory.** Model output is versioned evidence with provenance. It never authorizes filesystem changes, and providers never write the ledger directly.

## What works now

- **Indexing:** incremental, resumable inventory with scan generations, rename continuity, SHA-256 identity, and exact-duplicate detection.
- **Extraction and search:** text extraction (plain text, PDF, DOCX), FTS5 lexical search, and embedding search over document segments with offline, hash-pinned local models.
- **Evidence pipeline:** versioned provider/workflow releases, persistent JSONL worker protocol, resource-bounded admission, atomic append-only evidence, and JSONL import from agents or reviewers.
- **Media:** deterministic thumbnails and dHash/pHash near-duplicates, Apple Vision OCR, and sensitive-media review with independent local consensus.
- **Organization:** typed query and organization specs, immutable selections, hashed proposals, preflight, move/copy/quarantine plans, and verified undo; case-driven clustering with agent interpretation.
- **Agent surface:** a task-oriented CLI (`start`, `inspect`, `find`, `organize`, `review`, `apply`, `verify`, `undo`, `resume`) with bounded `context`, `capabilities`, and `explain` output, a read-only MCP adapter, and a subprocess-only black-box test harness.

## Quickstart (disposable synthetic data)

Requires Python 3.11+, macOS (for the native Trash path), and `jq`. Nothing here touches personal files, and the ledger lives in a temp directory.

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'

export PFI_STATE_DIR="$(mktemp -d)"
DEMO="$(mktemp -d)"
mkdir -p "$DEMO/inbox/old"
printf 'Grocery receipt: apples, coffee, bread.' > "$DEMO/inbox/receipt.txt"
cp "$DEMO/inbox/receipt.txt" "$DEMO/inbox/old/receipt.txt"     # exact duplicate
printf 'Flight to Seattle on June 8.' > "$DEMO/inbox/trip.txt"

bin/pfi init
bin/pfi index "$DEMO/inbox"                          # catalog + hash + duplicates
bin/pfi extract-text --root "$DEMO/inbox"
bin/pfi search receipt --root "$DEMO/inbox"          # lexical search

# Task surface: dedupe through a case
CASE=$(bin/pfi start "$DEMO/inbox" --objective "Review duplicate receipts" | jq -r .case_id)
bin/pfi inspect --case "$CASE" > /dev/null
bin/pfi find --case "$CASE" --duplicates             # selects only the redundant copy
bin/pfi organize --case "$CASE" --effect move --destination "$DEMO/duplicates"  # shadow plan only
PLAN=$(bin/pfi review --case "$CASE" | jq -r .plan_hash)
bin/pfi apply --case "$CASE" --approved-plan "$PLAN" --actor me   # the hash is the approval
bin/pfi verify --case "$CASE"
bin/pfi undo --case "$CASE" --approve --actor me     # restores the original tree
```

`scripts/rc_demo.py` runs a larger generated lifecycle (baseline, enrichment, search, selection, proposal, move, undo, limits, diagnostics) and cleans up after itself. Agent protocol: [`skills/pfi/SKILL.md`](skills/pfi/SKILL.md); `python3 scripts/install_skills.py` links the skills into local agent directories.

## Tests

```sh
PYTHONPATH=src python3 -m pytest -q    # 272 tests, roughly three minutes
```

Tests use generated temporary roots and need no network or model downloads.

## Status

Active prototype and work in progress, built as a research vehicle for safe agent-driven file organization. The ledger schema (v23) and CLI are still changing. Internal milestone codes (M8, M9, ...) in the changelog and `docs/` are development phases; [`docs/ROADMAP.md`](docs/ROADMAP.md) explains them.

## Limits

- macOS-first: Apple Vision OCR, APFS clonefile, and the native Trash are macOS-only.
- Semantic organization is not wired into the task surface yet (`pfi enrich` reports unsupported); `find` supports exact duplicates only. Clustering and vector search work through low-level commands.
- Brute-force vector search suits personal-scale corpora. Local model weights are optional (`pip install -e '.[ml]'`) and download lazily.
- No UI, no cloud providers, no whole-disk indexing, no cross-volume moves.

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [Quick start (extended)](docs/QUICKSTART.md) · [North star](docs/current/NORTH_STAR.md) · [Decision records](docs/current/DECISIONS.md) · [Transactions](docs/TRANSACTIONS.md) · [Evidence contract](docs/EVIDENCE-CONTRACT.md) · [Spec contracts](docs/SPEC-CONTRACTS.md) · [Providers](docs/PROVIDERS.md) · [Roadmap](docs/ROADMAP.md) · [Acceptance record](docs/current/ACCEPTANCE.md) · [Changelog](CHANGELOG.md)
