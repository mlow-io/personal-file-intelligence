# Search Commands

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" search "receipt camera" --root /absolute/root --ext pdf --limit 100
"$PFI" search "receipt camera" --root /absolute/root --save-selection
"$PFI" vector-search "technical screenshots about CPU cache" \
  --root /absolute/root --kind embedding.visual --release RELEASE_ID --save-selection
"$PFI" selection-show SELECTION_ID
"$PFI" summary selection SELECTION_ID --limit 50
"$PFI" evidence-list FILE_ID
"$PFI" query-run /absolute/query-spec.json
```

Lexical search uses SQLite FTS5 over names, paths, and extracted text. Vector search uses a pinned release and a streaming bounded-memory exact top-k baseline; its result reports candidate count, dimensions, bytes read, and latency.

QuerySpec handles repeatable instructions with exceptions. It supports extension, MIME, path glob, lexical, size/date, current evidence, and typed relationship predicates. Use schema version 1 and a bounded registered root. See `~/personal-file-intelligence/docs/SPEC-CONTRACTS.md` and `examples/query-spec.example.json`.
