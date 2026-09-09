---
name: pfi-enrich-files
description: Evaluate providers and fill versioned evidence requirements using deterministic processors, local models, or owner-directed bounded review. Use when file search or organization lacks text, visual, semantic, OCR, safety, description, or classification evidence; not as authority to mutate files.
---

# PFI Enrich Files

Use `bin/pfi` (or `~/personal-file-intelligence/bin/pfi`). Evidence is advisory and versioned; it never authorizes filesystem mutation.

## Workflow

1. Start from a saved selection whenever possible.
2. Load or identify a versioned workflow and start with `summary evidence WORKFLOW --selection SELECTION_ID`; page only the exceptions needed for planning. Use full `evidence-coverage` only when creating exact work.
3. Load the required providers and escalation policy, then create and run a resumable job with an explicit `--resource-profile`. Resume the same job after interruption; never recreate completed work casually. If resource admission pauses, reduce the scope/profile only with the owner's intent or wait for host pressure to clear.
4. Choose the cheapest sufficient enrichment:
   - SHA-256 and normalized thumbnail/perceptual hashes before learned visual models;
   - text extraction before summaries;
   - lexical evidence before embeddings;
   - fast local classifier before a stronger local model;
   - bounded agent/VLM review only for unresolved files.
5. For `external-agent` items, inspect the bounded `external_requests`, produce JSONL keyed by `job_item_id`, and use `job-result-import`.
6. Leave uncertain decisions as `ambiguous`; let the policy escalate. Use `correction-add` only for an explicit owner correction, not an agent preference.
7. Re-run the bounded evidence/job summaries and report remaining typed needs, stable handles, truncation, and continuation cursor.

Requirements may declare upstream `input_evidence`. Do not bypass a `blocked_dependency` item or manually duplicate preprocessing; continue the same job so it can release downstream work and record provenance.

For several roots or workflows, prefer one validated `runspec-run` over manually invoking every stage. RunSpecs may compose baseline and registered workflow jobs, remain resource-bounded, and stop before approval; they never authorize organization mutation.

Model candidates are not selected by reputation. Before choosing a provider/threshold, use immutable releases and hash-pinned evaluation sets. Read [references/evaluation.md](references/evaluation.md) when creating a corpus, comparing releases, or changing a model decision.

Local Nomic/SigLIP2 providers download only on first intentional use. PFI has no
direct cloud provider. An owner may explicitly export a bounded external-agent
request and later import its JSONL evidence; PFI never dispatches the upload.
Never place a credential in a manifest, result, or ledger field.

For sensitive-media escalation, read [references/sensitive-media.md](references/sensitive-media.md). For external evidence format, read [references/evidence-import.md](references/evidence-import.md).
