# Sensitive-Media Escalation

The configuration is `~/personal-file-intelligence/config/sensitive-media.example.toml`.

It intentionally contains placeholder model IDs. Select and calibrate models against a private evaluation corpus before relying on them. A three-tier workflow is:

1. Fast local image-safety classifier on MPS.
2. Stronger local classifier only for the uncertain band.
3. Local or human review for remaining ambiguity. Do not assume a cloud VLM will accept sensitive inputs.

Run:

```sh
~/personal-file-intelligence/bin/pfi classify-sensitive SELECTION_ID \
  --config /absolute/calibrated-sensitive-media.toml
```

The result stores each tier trace plus a synthesized `classification.sensitive` artifact. An ambiguous subset becomes a new selection. Never equate this classification with permission to delete or expose material.

Before selecting either local classifier, create an owner-labeled private evaluation set and compare pinned releases with `provider-benchmark`. Record false-negative rate, calibration, safe/unsafe thresholds, abstention accuracy, latency/memory, and the non-cloud fallback in a model decision record.
