# Search Commands

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" search "receipt camera" --root /absolute/root --ext pdf --limit 100
"$PFI" search "receipt camera" --root /absolute/root --save-selection
"$PFI" semantic-search "technical screenshots about CPU cache" \
  --root /absolute/root --model MODEL_ID --device mps --save-selection
"$PFI" selection-show SELECTION_ID
"$PFI" evidence-list FILE_ID
```

Lexical search uses SQLite FTS5 over names, paths, and extracted text. Semantic search is exact brute-force cosine search over persisted vectors and is appropriate for a personal corpus after embeddings exist.

