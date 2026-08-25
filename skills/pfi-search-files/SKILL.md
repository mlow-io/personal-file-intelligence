---
name: pfi-search-files
description: Search the persistent PFI ledger by filenames, paths, extracted text, metadata filters, or optional local embeddings, and save inspectable selection snapshots. Use for repeated or evidence-backed local file discovery; not for a tiny one-off lookup that ordinary filesystem search solves faster.
---

# PFI Search Files

Use `~/personal-file-intelligence/bin/pfi` and prefer bounded results.

## Workflow

1. Check `roots` and refresh the requested root with the indexing skill if the ledger is absent or materially stale.
2. Use lexical search first. Apply root and extension filters before asking for more expensive evidence.
3. Use semantic search only when lexical/path evidence is insufficient and compatible vectors already exist.
4. Use `--save-selection` when results will feed enrichment or organization.
5. Explain matches using returned paths, scores, and evidence summaries. Do not claim completeness when relevant formats were not extracted or indexed.

Read [references/commands.md](references/commands.md) for the compact command sequence.
