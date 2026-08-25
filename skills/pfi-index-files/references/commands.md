# Index Commands

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" roots
"$PFI" scan /absolute/selected/root
"$PFI" scan /absolute/selected/root --hash
"$PFI" hash --root /absolute/selected/root --limit 1000
"$PFI" extract-text --root /absolute/selected/root --limit 1000
"$PFI" jobs
```

`scan` records metadata and reconciles missing paths. `--hash` computes SHA-256. `extract-text` stores versioned artifacts and updates FTS5. Unsupported file formats are recorded as bounded failures rather than silently interpreted.

