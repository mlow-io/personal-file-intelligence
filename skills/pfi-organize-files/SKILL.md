---
name: pfi-organize-files
description: Compile a saved PFI selection into reviewed move, APFS-copy, native trash, or private-quarantine plans and execute only through an expiring exact capability. Use for bounded local organization after search/evidence review; never for raw unrecoverable delete (rm -rf), overwrite, arbitrary quarantine paths, or unreviewed broad mutation.
---

# PFI Organize Files

Use `bin/pfi` (or `~/personal-file-intelligence/bin/pfi`). The CLI, not the agent, owns mutation authority.

## Workflow

1. Require an immutable saved selection. Inspect its counts, bytes, facets, and representative paths with `summary selection SELECTION_ID`; drill into exact rows only as needed.
2. Inspect evidence for ambiguous files. Request enrichment rather than guessing when evidence could change destinations.
3. Prefer OrganizationSpec v1 for ordered rules, exclusions, precedence, unmatched policy, and move/copy/quarantine/trash effects. Companions (.xmp, .mov, Live Photos, RAW+JPEG pairs) automatically co-move. Compile with `--shadow` first.
4. Persist the proposal, then run `proposal-show` and `proposal-preflight` immediately before approval. Preflight verifies companion co-movement, guards package boundaries (.app), and checks disk space buffers.
5. Present exact affected paths, effects, item/byte totals, issues, summary, and plan hash to the user.
6. Stop until the user explicitly approves that exact reviewed plan. Only then call `approval-create` with the exact hash, reviewed effects (e.g. `--effect trash`), a short expiration, and tight item/byte ceilings.
7. Apply using the returned `approval_id` and matching actor. Never treat a hash, old approval, or broad user intent as an execution capability.
8. Report transaction and effect results. For any partial state, run `transaction-recovery` before proposing undo or new work.

Hard limits: moves/copies stay within one registered root; deletions are safely routed to macOS Trash (~/.Trash); quarantine destinations are engine-controlled; no raw unrecoverable deletions; no mutation inside application packages (.app); no mutation when preflight reports an issue. Undo is 100% reversible with exact transaction-ID confirmation.

Read [references/proposal-contract.md](references/proposal-contract.md) before creating or applying a proposal.
