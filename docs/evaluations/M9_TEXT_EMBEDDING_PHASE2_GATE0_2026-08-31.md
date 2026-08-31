# M9 Text-Embedding Phase 2 — Private Gate 0

**Date:** August 31, 2026  
**Decision:** Hold corpus expansion; select BGE Small EN v1.5 as the M9 Phase-3 reference  
**Privacy:** Aggregate-only record. No private paths, query text, item-level judgments, hashes, embeddings, or ledger content are included.

## Gate result

The owner-approved private Gate-0 run completed fully offline on 12 distinct text-rich documents and eight pre-results retrieval queries spanning known-item, paraphrase, topical, context/date, and distractor-sensitive families. Both releases achieved complete current-vector coverage, zero failed evaluation items, zero uploaded bytes, and fresh-process zero-item reuse. The host remained responsive and used no swap.

| Measurement | BGE Small EN v1.5 | EmbeddingGemma 300M |
|---|---:|---:|
| Recall@1 | 0.6042 | 0.6042 |
| Recall@3 | 0.9583 | 0.8958 |
| Recall@5 | 1.0000 | 0.8958 |
| MRR | 1.0000 | 1.0000 |
| nDCG@3 | 0.9880 | 0.9437 |
| nDCG@5 | 0.9940 | 0.9437 |
| Document embedding throughput | 18.13 items/s | 1.87 items/s |
| Document worker peak memory | 510,967,808 bytes | 899,858,432 bytes |
| Evaluation peak memory | 542,801,920 bytes | 1,177,796,608 bytes |
| Vector dimensions | 384 | 768 |
| Vector bytes for 12 documents | 18,432 | 36,864 |

The owner-directed rank review found seven rank-one ties and one BGE win. Gemma's nDCG@3 was `0.0443` lower, so it did not meet the predeclared rule requiring at least a `0.05` improvement plus a material review win.

## Decision and limitations

BGE Small remains the selected low-memory reference. Corpus expansion is held rather than stopped because the result is useful and reproducible, but a larger version of the same whole-document test would not address its main weakness: all 12 long documents were truncated by both providers. M10 must evaluate bounded chunk/page identity and retrieval rather than interpreting this result as proof that first-window whole-document embeddings are sufficient.

M9 Phase 3 may convert only the pinned BGE release and must preserve tokenizer, query prefix, 512-token truncation, CLS pooling, L2 normalization, and 384-dimensional output semantics. Core ML is adopted only if vector parity and measured operational benefit justify it; Python/MPS remains the fallback.

## Gate evidence

- Private manifest, relevance judgments, ledger, report, review packet, and decision remain owner-only outside Git.
- Baseline reconciliation and immutable candidate selection completed before model work.
- Both models ran sequentially through ordinary durable jobs and release-specific canonical vectors.
- Fresh-process reuse produced zero new document embedding work for both releases.
- The repository-safe suite reached 91 passing tests before the private run.
- No cloud call, model download, filesystem organization, or mutation capability was used.
