---
name: pfi-search-files
description: Search the persistent PFI ledger and compile precise include/exclude, evidence, relationship, path, and metadata criteria into immutable selection snapshots. Use for repeated or evidence-backed discovery and organization inputs; not for a tiny lookup ordinary filesystem search solves faster.
---

# PFI Search Files

Use `~/personal-file-intelligence/bin/pfi` and prefer bounded results.

## Workflow

1. Check `roots` and refresh the requested root with the indexing skill if the ledger is absent or materially stale.
2. Use lexical search first. Apply root and extension filters before asking for more expensive evidence.
3. Use semantic search only when lexical/path evidence is insufficient and compatible vectors already exist.
4. For niche requests with exceptions, write QuerySpec v1 and run `query-run`; use direct `search --save-selection` only for simple lexical retrieval.
5. Treat the returned selection as immutable. Inspect large selections with `summary selection SELECTION_ID` and cursor through representative rows; if a repeated spec changes membership, inspect its explicit refresh diff rather than silently accepting new files.
6. Explain matches using returned paths and current evidence. Do not claim completeness when relevant formats were not extracted or required evidence is missing.

Read [references/commands.md](references/commands.md) before writing a QuerySpec or producing an organization input.
