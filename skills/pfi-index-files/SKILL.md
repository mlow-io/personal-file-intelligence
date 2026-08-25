---
name: pfi-index-files
description: Index or refresh one explicitly selected local directory in the persistent PFI ledger, including metadata, optional content hashes, and basic text extraction. Use for new roots, stale indexes, duplicate foundations, or preparing files for search; not for file mutation.
---

# PFI Index Files

Use `~/personal-file-intelligence/bin/pfi`. All commands return JSON.

## Workflow

1. Confirm the requested directory is bounded and explicit. Never substitute the home directory or whole disk.
2. Inspect registered roots with `pfi roots`.
3. Run `pfi scan <directory>`. Add `--hash` only when exact identity or duplicate analysis is relevant.
4. Run `pfi extract-text --root <directory>` when document content will improve the task.
5. Report the scan ID, counts, errors, and whether hashing or extraction remains incomplete.

Indexing is read-only. Do not reorganize, quarantine, or delete files while using this skill.

Read [references/commands.md](references/commands.md) when command flags or output relationships are needed.
