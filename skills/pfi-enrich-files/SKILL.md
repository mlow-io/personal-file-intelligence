---
name: pfi-enrich-files
description: Evaluate and fill versioned evidence requirements using local providers, MPS classifiers, embeddings, or bounded external-agent review. Use when search or organization lacks text, semantic, safety, description, or classification evidence; not as authority to mutate files.
---

# PFI Enrich Files

Use `~/personal-file-intelligence/bin/pfi`. Evidence is advisory and versioned; it never authorizes filesystem mutation.

## Workflow

1. Start from a saved selection whenever possible.
2. Load or identify a versioned workflow and run `evidence-coverage`; use its exact `needs` instead of reprocessing every file.
3. Load the required providers and escalation policy, then create and run a resumable job. Resume the same job after interruption; never recreate completed work casually.
4. Choose the cheapest sufficient enrichment:
   - text extraction before summaries;
   - lexical evidence before embeddings;
   - fast local classifier before a stronger local model;
   - bounded agent/VLM review only for unresolved files.
5. For `external-agent` items, inspect the bounded `external_requests`, produce JSONL keyed by `job_item_id`, and use `job-result-import`.
6. Leave uncertain decisions as `ambiguous`; let the policy escalate. Use `correction-add` only for an explicit owner correction, not an agent preference.
7. Re-run `evidence-coverage` and report remaining typed needs.

For sensitive-media escalation, read [references/sensitive-media.md](references/sensitive-media.md). For external evidence format, read [references/evidence-import.md](references/evidence-import.md).
