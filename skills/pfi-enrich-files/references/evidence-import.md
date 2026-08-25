# External Evidence

Preferred resumable workflow:

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" workflow-load /absolute/workflow.json
"$PFI" provider-load /absolute/provider.json
"$PFI" policy-load /absolute/policy.json
"$PFI" evidence-coverage WORKFLOW --selection SELECTION_ID
"$PFI" job-create WORKFLOW --selection SELECTION_ID --policy POLICY
"$PFI" job-run JOB_ID --worker-id codex
```

The run returns bounded `external_requests` only when a tier requires agent/VLM review. Each result line uses the exported `job_item_id`:

```sh
"$PFI" job-result-import /absolute/results.jsonl
"$PFI" evidence-coverage WORKFLOW --selection SELECTION_ID
```

Each result includes `job_item_id`, `payload`, `model`, `version`, and confidence when meaningful. The durable job supplies file, kind, provider, and attempt provenance. Direct `evidence-import` remains available for existing independent evidence that was not created by a PFI job.

Optional text embeddings:

```sh
~/personal-file-intelligence/bin/pfi embed-text \
  --selection SELECTION_ID --model MODEL_ID --device mps
```
