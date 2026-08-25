# Provider Evaluation

Keep benchmark truth/predictions separate from production evidence. Evaluation-set files and retrieval relevance targets must already have SHA-256 identities.

```sh
PFI=~/personal-file-intelligence/bin/pfi
"$PFI" release-register /absolute/model-release.json
"$PFI" eval-create /absolute/eval-set.json
"$PFI" eval-show EVAL_SET
"$PFI" provider-benchmark EVAL_SET \
  --release LOCAL_RELEASE --release CHALLENGER_RELEASE \
  --markdown /absolute/benchmark.md
```

Use `eval-run` for one release and `eval-report` to persist its Markdown report. External-agent evaluation results return through `eval-result-import`, keyed by both `eval_run_id` and `eval_item_id`.

Do not auto-select a winner from one aggregate score. Complete `docs/templates/MODEL_DECISION.md` with task quality, abstention behavior, latency, memory, tokens/cost, uploaded bytes, privacy/license limits, rejected challengers, and a reevaluation trigger. For sensitive classification, prioritize owner-defined false-negative tolerance and a non-cloud ambiguous tier.
