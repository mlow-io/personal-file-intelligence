---
name: pfi-enrich-files
description: Add or inspect versioned evidence for files in the PFI ledger using extraction, embeddings, configurable MPS classifiers, or bounded external-agent review. Use when search or organization lacks OCR, semantic, safety, description, or classification evidence; not as authority to mutate files.
---

# PFI Enrich Files

Use `~/personal-file-intelligence/bin/pfi`. Evidence is advisory and versioned; it never authorizes filesystem mutation.

## Workflow

1. Start from a saved selection whenever possible.
2. Inspect current evidence with `evidence-list` or `selection-show` before generating more.
3. Choose the cheapest sufficient enrichment:
   - text extraction before summaries;
   - lexical evidence before embeddings;
   - fast local classifier before a stronger local model;
   - bounded agent/VLM review only for unresolved files.
4. Persist every external conclusion through `evidence-import` with provider, model, version, confidence, and payload.
5. Leave uncertain decisions as `ambiguous`; do not manufacture certainty.

For sensitive-media escalation, read [references/sensitive-media.md](references/sensitive-media.md). For external evidence format, read [references/evidence-import.md](references/evidence-import.md).
