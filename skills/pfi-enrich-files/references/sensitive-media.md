# Sensitive-Media Escalation

The current workflow is `sensitive-media-local-consensus` with policy `sensitive-local-consensus`.

Select and calibrate candidates against a private evaluation corpus before relying on them. The staged workflow is:

1. Apple’s on-device system analyzer and a pinned Apache-2.0 ViT produce independent evidence.
2. Deterministic consensus accepts only two-way safe/unsafe agreement.
3. Local owner/human review handles unavailable analysis, disagreement, or ambiguity. Do not assume a cloud VLM will accept sensitive inputs.

Run:

```sh
~/personal-file-intelligence/bin/pfi job-create \
  sensitive-media-local-consensus --selection SELECTION_ID --policy sensitive-local-consensus
~/personal-file-intelligence/bin/pfi job-run JOB_ID --worker-id codex
```

The result stores both input artifacts, their provenance, and a synthesized `classification.sensitive` artifact. Never equate this classification with permission to delete or expose material.

Before selecting either local classifier, create an owner-labeled private evaluation set and compare pinned releases with `provider-benchmark`. Record false-negative rate, calibration, safe/unsafe thresholds, abstention accuracy, latency/memory, and the non-cloud fallback in a model decision record.
