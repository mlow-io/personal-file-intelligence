# Proposal Contract

```json
{
  "selection_id": "selection-id",
  "summary": "Move reviewed receipts into Finance/Receipts",
  "operations": [
    {
      "file_id": "selected-file-id",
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
"$PFI" proposal-apply PROPOSAL_ID --approve EXACT_PLAN_HASH --actor human
"$PFI" transactions
"$PFI" transaction-undo TRANSACTION_ID --approve TRANSACTION_ID --actor human
```

Approval is bound to the exact plan hash. If source identity or destination state changes, preflight blocks execution. Undo blocks if a moved destination changed or the original path became occupied.

