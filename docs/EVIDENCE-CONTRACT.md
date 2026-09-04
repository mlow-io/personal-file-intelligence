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

## Readiness, not just accumulation

Versioned workflow requirements define which evidence kinds apply to which files, optional provider constraints, minimum confidence, maximum age, and worker configuration. `evidence-coverage` evaluates a selection or root and reports one state for each applicable requirement:

- `ready`: a completed, current artifact meets the requirement.
- `missing`: no matching artifact exists.
- `stale`: the file input changed or the maximum age expired.
- `failed`: the newest matching artifact did not complete.
- `low_confidence`: evidence exists but is below the workflow threshold.
- `corrected`: an active user correction supplies the authoritative value.
- `inapplicable`: the requirement does not apply to this file type or size.

This is the boundary between a search index and an operable agent system: an agent can request only the missing work instead of re-reading every file.

## Corrections and provenance

Corrections supersede earlier corrections but never delete model artifacts. A requirement may declare `config.input_evidence`; its job item remains dependency-blocked until current inputs exist. Artifact inputs then record the exact upstream artifacts and hashes. Embeddings are stored as binary `vector_artifacts` bound one-to-one to their evidence artifact, so configuration/input identity and provenance are not lost in a model-only vector key.

## Relationships

Relationships are typed and distinguish their authority:

- `exact` for mathematical facts such as equal SHA-256 content.
- `inferred` for perceptual, embedding, VLM, or language-model conclusions.
- `user` for an explicit owner assertion.

Confidence and review status are separate. Exact duplicate relationships are materialized with `relationships-build-exact`; inferred relationships should cite an evidence artifact when possible.

## Provider result contract

A `command-json` provider receives one request containing `job_item_id`, stable `file_id`, bounded path/metadata, requested evidence kind, and requirement configuration. It returns:

```json
{
  "model": "model-or-script-id",
  "version": "1",
  "status": "completed",
  "confidence": 0.93,
  "payload": {"decision": "...", "labels": ["..."]}
}
```

An external-agent JSONL result adds the exported `job_item_id`. The engine supplies file, kind, provider, input identity, and attempt provenance from the durable job record rather than trusting the worker to reconstruct them.

PFI has no direct cloud-provider adapter. An owner may explicitly export a bounded
agent-review request; if the chosen reviewer uses a cloud model, that is external
review evidence and must retain its privacy scope. It never becomes automatic
escalation or filesystem authority.
