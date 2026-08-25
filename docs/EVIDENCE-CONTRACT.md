# Evidence Contract

External agents and workers import newline-delimited JSON records:

```json
{
  "file_id": "stable-ledger-id",
  "kind": "classification.sensitive",
  "provider": "local-vlm",
  "model": "model-id",
  "version": "model-or-prompt-version",
  "confidence": 0.94,
  "config": {"policy": "sensitive-media-v1"},
  "payload": {
    "decision": "safe|unsafe|ambiguous",
    "labels": ["..."],
    "reason": "bounded explanation"
  }
}
```

Required fields are `file_id`, `kind`, `provider`, and `payload`. The ledger adds an artifact ID, timestamps, configuration hash, and an input identity derived from the content hash or scan fingerprint.

Recommended kinds include:

- `text.extract`
- `text.summary`
- `classification.sensitive`
- `classification.document`
- `description.image`
- `description.document`
- `relation.near_duplicate`
- `agent.review`

Classification values are evidence. They do not authorize a move, quarantine, or deletion.

