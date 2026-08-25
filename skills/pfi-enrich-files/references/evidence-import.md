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

Pinned dependency-aware text embeddings and search:

```sh
"$PFI" job-create text-retrieval-index --selection SELECTION_ID --policy local-text-retrieval
"$PFI" job-run JOB_ID --worker-id codex
"$PFI" vector-search "QUERY" --kind embedding.text --release nomic-text-768@1
```

The older direct `embed-text` command remains available for experiments, but it does not provide the artifact-bound release/provenance guarantees of the workflow above.
