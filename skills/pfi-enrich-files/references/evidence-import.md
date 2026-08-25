# External Evidence

Export bounded records for agent or VLM inspection:

```sh
~/personal-file-intelligence/bin/pfi review-export SELECTION_ID \
  --kind classification.sensitive --limit 25
```

Import JSONL results:

```sh
~/personal-file-intelligence/bin/pfi evidence-import /absolute/results.jsonl
```

Each JSON line requires `file_id`, `kind`, `provider`, and `payload`. Include `model`, `version`, `confidence`, and a bounded reason whenever available. See `~/personal-file-intelligence/docs/EVIDENCE-CONTRACT.md`.

Optional text embeddings:

```sh
~/personal-file-intelligence/bin/pfi embed-text \
  --selection SELECTION_ID --model MODEL_ID --device mps
```

