# Index Commands

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" roots
"$PFI" scan /absolute/selected/root
"$PFI" scan /absolute/selected/root --hash
"$PFI" hash --root /absolute/selected/root --limit 1000
"$PFI" doctor
"$PFI" ledger-backup
"$PFI" jobs
```

`scan` records metadata and reconciles missing paths. `--hash` computes SHA-256. `doctor` checks SQLite, derived indexes, interrupted work, roots, and file fingerprint drift. Backup uses SQLite's verified online backup mechanism and refuses overwrite.
