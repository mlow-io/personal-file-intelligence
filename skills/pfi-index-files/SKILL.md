---
name: pfi-index-files
description: Index or refresh one explicitly selected local directory in the persistent PFI ledger, including metadata and optional content hashes, then diagnose catalog drift. Use for new roots, stale indexes, duplicate foundations, or preparing files for search; not for file mutation.
---

# PFI Index Files

Use `bin/pfi` (or `~/personal-file-intelligence/bin/pfi`). All commands return JSON.

## Workflow

1. Confirm the requested directory is bounded and explicit. Never substitute the home directory or whole disk.
2. Inspect registered roots with `pfi roots`.
3. Run `pfi index <directory>` for the standard resumable baseline: catalog, incremental SHA-256, applicable thumbnails/pHash, duplicate relationships, and summary. Retain the returned `run_id`; after interruption use `pfi index --resume RUN_ID` rather than starting over.
4. Run `pfi doctor` after a substantial refresh or when ledger/filesystem state is suspect.
5. Use the enrichment skill for extraction or model work; do not mix indexing with an unbounded enrichment run.
6. Report the parent run ID, child scan/job handles, counts, refusal reasons, and whether any stage remains partial. Use `pfi run-show RUN_ID` for drill-down.

Indexing is read-only. Do not reorganize, quarantine, or delete files while using this skill. Make a verified `ledger-backup` before unusual maintenance or migration work.

Read [references/commands.md](references/commands.md) when command flags or output relationships are needed.
