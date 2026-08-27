# Immediate Personal Quick Start

**Release-candidate note:** the baseline, provider contracts, resource governor, persistent-worker fixture, and bounded RunSpec/summary surface are implemented. Use them on disposable or deliberately bounded roots while RC5 stress and acceptance checks continue; broad personal-folder model enrichment still waits for those gates in [`current/PLAN.md`](current/PLAN.md).

```sh
cd ~/personal-file-intelligence
mkdir -p /tmp/pfi-demo
printf 'Example receipt' > /tmp/pfi-demo/receipt.txt
export PFI_STATE_DIR=/tmp/pfi-state
bin/pfi index /tmp/pfi-demo
bin/pfi doctor
```

`index` registers only the deterministic media components it needs and does not download model weights. It returns a durable run handle. Use `bin/pfi run-show RUN_ID` to inspect stage/attempt history and `bin/pfi index --resume RUN_ID` after interruption. Run `bootstrap` separately before using the broader optional workflow/model catalog; bootstrap itself is idempotent and does not download weights.

For a compact agent-facing view, use `bin/pfi summary duplicates --root /absolute/root`, `summary job JOB_ID`, `summary selection SELECTION_ID`, or `summary evidence WORKFLOW --root /absolute/root`. Every summary reports row/byte counts, truncation, and a continuation cursor.

## Bounded composite runs

Create a RunSpec containing one or more roots, optional registered workflows with policies, a resource profile, hard limits, failure policy, and `"stop_before": "approval"`, then run:

```sh
bin/pfi runspec-run /absolute/run-spec.json
bin/pfi run-show RUN_ID
bin/pfi runspec-run --resume RUN_ID
```

This composes the existing durable baseline and workflow jobs. It does not execute organization mutations or download optional models on its own.

## Disposable full-lifecycle proof

```sh
scripts/rc_demo.py
```

The script generates its own documents, exact duplicates, similar images, and oversized input; it then proves baseline reuse, local/external enrichment, evidence search, immutable selection, reviewed capability, move, undo, bounded summaries, and clean diagnostics. It deletes the workspace by default; pass `--keep` to inspect it.

## Cheap media fingerprints

```sh
bin/pfi index /absolute/bounded-root \
  --max-media-items 5000 --max-pairwise-comparisons 2000000
```

This creates SHA-256 identity, local normalized thumbnails, dHash/pHash evidence, and exact/inferred duplicate relationships. Reported near duplicates remain inferred and unreviewed; SHA-256 remains the exact tier. Exceeding a declared media/comparison ceiling produces a resumable partial run instead of unbounded work.

## Native document OCR

```sh
bin/pfi job-create scanned-document-ocr --root /absolute/scanned-documents --policy local-document-ocr
bin/pfi job-run JOB_ID --worker-id codex --resource-profile interactive
```

The first run builds the checked-in Swift provider. It uses structured Apple Vision document recognition on macOS 26+ and stays on-device.

## Optional local retrieval models

Install the optional environment only when ready to download and benchmark the pinned candidates:

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[ml,dev]'
bin/pfi job-create text-retrieval-index --root /absolute/documents --policy local-text-retrieval
bin/pfi job-run JOB_ID --worker-id codex
bin/pfi vector-search "tax receipt from last summer" --kind embedding.text --release nomic-text-768@1 --root /absolute/documents
```

Use `visual-retrieval-index`, `local-visual-retrieval`, `embedding.visual`, and `siglip2-base-224@1` for text-to-image retrieval. The first model invocation downloads its exact locked revision; bootstrap itself never does.

Cloud challengers are optional and require an explicit environment and policy:

```sh
.venv/bin/pip install -e '.[cloud]'
export GEMINI_API_KEY='set-outside-the-repository'
export PFI_GEMINI_DATA_TIER='paid-no-training'  # descriptive audit label; verify your account terms
bin/pfi job-create cloud-document-description --root /absolute/bounded-corpus --policy explicit-gemini-vlm
bin/pfi job-run JOB_ID --worker-id codex
```

Do not use the cloud VLM as the final sensitive-media tier. Review the bounded file list first; the ledger records uploaded bytes and service usage, but an audit label does not configure the provider account.

## Evaluate before selecting

Copy a template from `examples/evaluation`, replace the handles with already indexed/hash-pinned files, and run:

```sh
bin/pfi eval-create /absolute/private-eval.json
bin/pfi provider-benchmark EVAL_SET \
  --release LOCAL_RELEASE --release CHALLENGER_RELEASE \
  --markdown /absolute/benchmark.md
```

The command reports per-run task quality, latency, memory, tokens, API cost, and uploaded bytes but deliberately does not name a winner. Complete `docs/templates/MODEL_DECISION.md` after reviewing weaknesses and thresholds.

## Sensitive-media local consensus

After creating and reviewing a private evaluation corpus, the candidate pipeline is:

```sh
bin/pfi job-create sensitive-media-local-consensus \
  --selection BOUNDED_IMAGE_SELECTION --policy sensitive-local-consensus
bin/pfi job-run JOB_ID --worker-id codex
```

It runs Apple’s system analyzer and a pinned local ViT as independent inputs. Only two-way agreement becomes a final safe/unsafe result; disagreement, either model’s ambiguity, or disabled Apple analysis becomes an external request for non-cloud owner review. The ViT downloads lazily. Do not expose the ambiguous subset to a cloud VLM by default.

## Simple search

```sh
bin/pfi extract-text --root /absolute/bounded-root
bin/pfi search "invoice receipt" --root /absolute/bounded-root --save-selection
```

## Requirement-driven enrichment

```sh
bin/pfi evidence-coverage basic-document-organization --selection SELECTION_ID
bin/pfi job-create basic-document-organization --selection SELECTION_ID --policy personal-default
bin/pfi job-run JOB_ID --worker-id codex
```

The job completes local text work and returns `external_requests` for unresolved classification. Write one JSONL result per request using `job_item_id`, `model`, `version`, `confidence`, and `payload`, then:

```sh
bin/pfi job-result-import /absolute/results.jsonl
bin/pfi evidence-coverage basic-document-organization --selection SELECTION_ID
```

## Precise search and organization

Copy the QuerySpec and OrganizationSpec examples, replace their handles, and compile:

```sh
bin/pfi query-run /absolute/my-query.json
bin/pfi organization-compile /absolute/my-organization.json --shadow
bin/pfi organization-compile /absolute/my-organization.json
bin/pfi proposal-show PROPOSAL_ID
bin/pfi proposal-preflight PROPOSAL_ID
```

After reviewing and explicitly approving the exact paths/effects/hash:

```sh
bin/pfi approval-create PROPOSAL_ID --plan-hash PLAN_HASH --effect move \
  --actor human --expires-minutes 15 --max-items ITEM_COUNT --max-bytes BYTE_COUNT
bin/pfi proposal-apply PROPOSAL_ID --approval APPROVAL_ID --actor human
```

Never script `approval-create` as an automatic consequence of proposal generation. The deliberate pause is the human authorization boundary.
