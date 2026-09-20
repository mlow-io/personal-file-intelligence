---
name: pfi
description: Operate PFI, the case-driven file-organization kit: start or resume a case on a bounded directory, inspect it, find verified exact duplicates, compile a shadow plan, get owner approval of the exact plan hash, apply, verify, and undo. Use for any PFI request.
---

# PFI

PFI is a headless file-intelligence kit for one Mac owner. It keeps a bounded evidence ledger (SQLite is canonical; the filesystem is the byte source) and turns reviewed selections into journaled, reversible organization transactions. Use `bin/pfi`. All task commands print single-line JSON; errors print `{"ok":false,"error_code":...,"recovery":...}` to stderr with exit 2.

## What you can do

- `pfi capabilities` is the live truth about supported intents. Today: organize (nested exact-duplicate organization). Enrichment, clustering, and semantic search remain low-level engine work for now.
- A session works one case: start (or resume) → inspect → find → organize (shadow) → review → owner approves the exact plan hash → apply → verify → undo if needed.

## Session protocol

1. New request on a directory: `pfi start <path> --objective "<owner's words>"`. Continuing work: run `pfi context --case <case_id>` first, every session, even without a transcript. The case is the shared memory; a second agent continues from the case ID alone (`pfi resume --case <id>`).
2. Follow `next_actions` from context and step outputs. Never carry selection handles, proposal handles, capability tokens, or hand-written spec JSON yourself — the case links them.
3. Request bounded detail with `--max-bytes` (4096–1048576) and follow `continuation` cursors. Never widen bounds silently.

```sh
pfi start ~/Inbox --objective "dedupe the downloads archive"
pfi context --case CASE_ID
pfi inspect --case CASE_ID
pfi find --case CASE_ID --duplicates
pfi organize --case CASE_ID --effect trash          # shadow plan, never mutates
pfi review --case CASE_ID                            # shows the exact plan hash
pfi apply --case CASE_ID --approved-plan PLAN_HASH --actor OWNER
pfi verify --case CASE_ID
pfi undo --case CASE_ID --approve
```

## Boundaries

| read-only | ledger writes | filesystem mutation |
|---|---|---|
| context, capabilities, explain, inspect, find, organize, review, verify, resume | start, inspect, find, organize, review, resume | apply, undo (requires `--approve`) |

- `organize` always compiles a shadow plan (`preview_only: true`); it never mutates files.
- Mutation happens only in `apply`, only against the exact reviewed plan hash, under a single-use capability minted from that hash.
- `undo` reverses a transaction from the journal while destinations are unchanged.

## When to ask the owner

- Before any apply or undo. Show the `pfi review --case <id>` output and the plan hash; approval binds that exact hash. Broad prior consent, a stale hash, or an inferred yes is insufficient.
- On any review warning, filename collision, ambiguous keeper choice, or item in `decisions_needed`.
- When the owner names a destination outside the root or asks for flattening, confirm it explicitly.

## Evidence and safety rules

- PFI never deletes or overwrites: effects are move (never overwrite) or native Trash; every transaction is journaled and reversible.
- Duplicate claims require verified SHA-256 identity; probe hashes are excluded automatically and are never content identity.
- Compound units (RAW plus sidecar, Live Photo pairs) move together; keeper copies stay in place.
- Symlinks are never followed or moved; iCloud placeholders are never downloaded; package (.app) internals are protected.
- Use a disposable directory and `--state-dir` for experiments. Never run organization against Desktop or another valuable directory.
- If a command fails: read `error_code`, run `pfi explain <error_code>`, follow the `recovery` command. Do not inspect PFI implementation source and do not reconstruct low-level state-machine steps during ordinary operation.

## Debugging

Low-level scan, query, cluster, proposal, approval, and transaction commands still exist for engine debugging, and the five legacy `pfi-*-files` skills redirect here. They are not the ordinary path.
