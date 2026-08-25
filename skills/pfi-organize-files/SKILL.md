---
name: pfi-organize-files
description: Turn a saved PFI selection into a reviewed same-root move proposal, run preflight, apply only with exact plan-hash approval, and undo unchanged transactions. Use for bounded local organization after search or enrichment; never for raw delete, overwrite, or unreviewed broad mutation.
---

# PFI Organize Files

Use `~/personal-file-intelligence/bin/pfi`. The CLI, not the agent, owns mutation authority.

## Workflow

1. Require an immutable saved selection. Inspect it with `selection-show`.
2. Inspect evidence for ambiguous files. Request enrichment rather than guessing when evidence could change destinations.
3. Create a JSON proposal specification containing only selected file IDs, relative destinations, and reasons.
4. Run `proposal-create`, `proposal-show`, and `proposal-preflight`.
5. Present the exact affected paths, issues, summary, and plan hash to the user.
6. Do not call `proposal-apply` until the user explicitly approves that reviewed plan. Pass the exact returned hash; never invent or silently reuse approval.
7. Report the transaction ID and outcome. If recovery is requested, inspect current state before using `transaction-undo`.

Hard limits: same registered root only, no overwrites, no deletes, no cross-volume fallback, and no mutation when preflight reports an issue.

Read [references/proposal-contract.md](references/proposal-contract.md) before creating or applying a proposal.
