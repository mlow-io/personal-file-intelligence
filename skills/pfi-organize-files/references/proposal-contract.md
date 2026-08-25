# Proposal Contract

```json
{
  "selection_id": "selection-id",
  "summary": "Move reviewed receipts into Finance/Receipts",
  "operations": [
    {
      "file_id": "selected-file-id",
      "action": "move",
      "destination_relative_path": "Finance/Receipts/receipt.pdf",
      "reason": "OCR and review identified a receipt"
    }
  ]
}
```

Commands:

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" proposal-create /absolute/proposal.json
"$PFI" proposal-show PROPOSAL_ID
"$PFI" proposal-preflight PROPOSAL_ID
"$PFI" approval-create PROPOSAL_ID --plan-hash EXACT_PLAN_HASH \
  --effect move --actor human --expires-minutes 15 --max-items ITEM_COUNT --max-bytes BYTE_COUNT
"$PFI" proposal-apply PROPOSAL_ID --approval APPROVAL_ID --actor human
"$PFI" transactions
"$PFI" transaction-recovery TRANSACTION_ID
"$PFI" transaction-undo TRANSACTION_ID --approve TRANSACTION_ID --actor human
```

Use `action: copy` for a verified retained-source copy. Use `action: quarantine` without a destination; the engine chooses the private path. There is no delete action.

The capability is bound to proposal, exact plan hash, actor, effects, root, limits, and expiration, and is consumed once. If source identity/content or destination state changes, preflight or execution blocks. Undo blocks if a transaction destination changed or the original path became occupied. See `~/personal-file-intelligence/docs/TRANSACTIONS.md`.
