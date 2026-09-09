---
name: pfi-search-files
description: Search the persistent PFI ledger using concise micro-DSL queries (ext, size, path, evidence) or progressive directory tree zoom, compiling criteria into immutable selection snapshots. Use for token-efficient discovery and organization inputs.
---

# PFI Search Files

Use `bin/pfi` (or `~/personal-file-intelligence/bin/pfi`) and prefer token-bounded results.

## Workflow

1. Check `roots` and inspect directory composition using `bin/pfi tree [root] [--path subpath] [--depth N] [--compact]`. This gives bounded hierarchical rollups without dumping flat file lists.
2. For fast discovery, use the Query Micro-DSL: `bin/pfi query "ext:pdf,docx size:>1M path:Documents/* evidence:ocr" [--format compact-table]`. This saves ~60% tokens compared to raw JSON.
3. Use lexical search or micro-DSL filters before asking for expensive model-based evidence.
4. Use semantic search only when lexical/path evidence is insufficient and compatible vectors already exist.
5. For complex multi-rule workflows with exceptions, compile a `QuerySpec v1` with `query-run`.
6. Treat the returned selection as immutable. Inspect large selections with `summary selection SELECTION_ID` and cursor through representative rows; if a repeated spec changes membership, inspect its explicit refresh diff rather than silently accepting new files.
7. Explain matches using returned paths and current evidence. Do not claim completeness when relevant formats were not extracted or required evidence is missing.

Read [references/commands.md](references/commands.md) before writing a QuerySpec or producing an organization input.
