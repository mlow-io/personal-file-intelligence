# M9 Phase 1 Text-Embedding Qualification

**Observed:** August 29, 2026

**Host:** Apple silicon, 16 GB unified memory, macOS 26.6.2

**Ledger schema:** 15

**Corpus:** eight repository-safe synthetic text documents and six retrieval queries

## Outcome

Both cached candidates completed entirely offline and achieved identical perfect ranking on this deliberately small fixture. BGE Small is the provisional low-memory reference because it used half the vector storage and materially less observed memory and latency. This is not a private-corpus quality decision; EmbeddingGemma remains the quality challenger for M9 Phase 2.

BGE Base was not added because BGE Small did not materially fail the Phase 1 fixture.

## Comparison

| Release | Profile | Dimensions | Recall@1 | MRR | nDCG@3 | Job wall (s) | Query mean (ms) | Peak memory | Vector bytes | Unchanged work |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bge-small-en-v1.5@1 | interactive | 384 | 1.000 | 1.000 | 1.000 | 4.034 | 728.542 | 521191424 | 12288 | 0 |
| embeddinggemma-300m@1 | balanced | 768 | 1.000 | 1.000 | 1.000 | 6.466 | 649.596 | 901611520 | 24576 | 0 |

## Pinned reference contracts

### bge-small-en-v1.5@1

- Model: `BAAI/bge-small-en-v1.5`
- Revision: `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`
- Ledger-local model-release hash: `691e45a65e01fd87ee1952cb975112550c47d316940e467407de594dbc39d861`
- Reproducible provider-manifest hash: `800307a6ca6cab1ff7c940d4e6bb8cd2b266e270478b095def467a832011cfbf`
- Artifact SHA-256: `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`
- Configuration: `{"backend": "transformers", "device": "mps", "dimensions": 384, "document_prefix": "", "dtype": "float32", "max_tokens": 512, "normalize": "l2", "offline_only": true, "pooling": "cls", "query_prefix": "Represent this sentence for searching relevant passages: "}`
- Resource declaration: `{"checkpoint_granularity": "item", "estimated_model_bytes": 536870912, "estimated_peak_item_bytes": 536870912, "exclusive_resources": ["gpu-heavy"], "max_batch_input_bytes": 4194304, "max_batch_items": 4, "privacy": "local", "resource_class": "local_model", "supports_batch": true}`
- Determinism: cosine `1.000000000`, maximum absolute difference `0`
- Malformed empty input refused: `True`
- Persistent worker starts during indexing: `[1]`
- Durable resume exercised: `True`
- Completed embedding attempts: `8`
- Inference-only throughput: `37.112` items/s
- Input tokens across indexed fixture: `225`
- Index/evaluation failures: `0` / `0`

### embeddinggemma-300m@1

- Model: `google/embeddinggemma-300m`
- Revision: `64614b0b8b64f0c6c1e52b07e4e9a4e8fe4d2da2`
- Ledger-local model-release hash: `c5f6f7bbc8af08fd3f4e62e95f48b4b885b44ea8f3d8d245626844147bafbea1`
- Reproducible provider-manifest hash: `6842c635b4f95915bf6743149a5dd7268be698f5bdac4756485df31e41403514`
- Artifact SHA-256: `cbf5a78393b6a033e0b8a63a57549964f7ed5c6fbeb4ba0694214f36123f2fd2`
- Configuration: `{"backend": "sentence-transformers", "device": "mps", "dimensions": 768, "document_prefix": "title: none | text: ", "dtype": "float32", "max_tokens": 2048, "normalize": "l2", "offline_only": true, "pooling": "model", "query_prefix": "task: search result | query: "}`
- Resource declaration: `{"checkpoint_granularity": "item", "estimated_model_bytes": 1342177280, "estimated_peak_item_bytes": 536870912, "exclusive_resources": ["gpu-heavy"], "max_batch_input_bytes": 4194304, "max_batch_items": 2, "privacy": "local", "resource_class": "local_model", "supports_batch": true}`
- Determinism: cosine `1.000000000`, maximum absolute difference `0`
- Malformed empty input refused: `True`
- Persistent worker starts during indexing: `[1]`
- Durable resume exercised: `False`
- Completed embedding attempts: `8`
- Inference-only throughput: `10.931` items/s
- Input tokens across indexed fixture: `288`
- Index/evaluation failures: `0` / `0`

## Exact commands

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 scripts/m9_text_qualification.py \
  --state-dir /absolute/disposable-state --report docs/evaluations/M9_TEXT_EMBEDDING_PHASE1_2026-08-29.md
```

The script bootstraps a fresh ledger, runs the baseline index, creates ordinary workflow jobs, verifies a zero-item unchanged rerun, imports the root-relative evaluation manifest, runs release-pinned retrieval evaluation, persists individual evaluation reports, checks bounded summaries and diagnostics, and writes this comparison.

## Limitations and next gate

- The fixture is intentionally small and separable; perfect ranking is a harness proof, not evidence of private-archive superiority.
- Reported memory is worker process peak RSS on this host, not a portable hardware guarantee.
- Query means include one cold model load followed by warm persistent-worker queries.
- The current executor checkpoints each expensive item; batch protocol limits are enforced but provider microbatch scheduling remains future measured work.
- No private content, private path, private embedding, cloud request, model download, BGE Base run, or Core ML conversion occurred.

Next: qualify these two releases on an explicitly designated bounded private corpus using an uncommitted manifest. Only after that evidence should the winner be exported to Core ML for output-parity and deployment benchmarking.
