# Index Commands

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" roots
"$PFI" index /absolute/selected/root
"$PFI" run-show RUN_ID
"$PFI" index --resume RUN_ID
"$PFI" hash --root /absolute/selected/root --limit 1000
"$PFI" summary duplicates --root /absolute/selected/root
"$PFI" doctor
"$PFI" ledger-backup
"$PFI" jobs
```

`index` owns the normal baseline and returns durable stage handles. Direct `scan` and `hash` remain diagnostic/maintenance primitives, not the default agent workflow. `doctor` checks SQLite, derived indexes, interrupted work, roots, and file fingerprint drift. Backup uses SQLite's verified online backup mechanism and refuses overwrite.
