# M9 Core ML Native Runtime Decision

**Decision:** retain the pinned Python/MPS BGE Small provider. Core ML is a qualified public-fixture challenger, but it is not adopted because the bounded owner-only retrieval confirmation stopped on incomplete/stale baseline input before it could safely evaluate the native release.

## Native contract result

The repository contains a focused Swift package at `providers/coreml-bge-embedding`. It keeps tokenization and request preparation outside the converted graph; accepts only the bounded JSONL worker protocol; verifies the generated package and vocabulary digests before model load; and binds its `ready` frame to the provider, selected BGE revision, converted artifact, frozen preprocessing contract, output schema, conversion lock, identity manifest, and requested compute policy.

The public fixture passed exactly at the Swift tokenizer boundary: input IDs, attention masks, token-type IDs, whitespace refusal, prefixing, character clipping, and the 2/64/256/511/512/513-token boundaries all matched. One persistent `.cpuOnly` worker served all nine non-refusal vectors. Against the frozen float32 reference it produced 27 non-tie rank checks with no inversion; worst maximum absolute error was `2.35e-7`, worst RMSE `6.69e-8`, minimum cosine `0.9999999999991425`, and maximum normalized-vector norm error `1.26e-8`. All are inside the predeclared gate.

The generated package remains outside Git. This decision applies only to external package digest `657c80e72e8280fee0aed1e98364d94d3fddbc9a6890d8a14967b8c3459b00e8`, BGE revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, and the pinned conversion/preprocessing identities.

## Conservative sequential benchmark

The public nine-vector fixture ran once per configuration, sequentially, with one persistent worker and no automatic batch tuning. Start/end swap was `0 MiB` for every run; macOS reported no thermal or performance warning. Core ML policy labels are requested policies only, not evidence of actual CPU, GPU, or Neural Engine placement.

| Runtime / requested policy | Cold load | Warm p50 / p95 | Throughput | Peak worker memory |
| --- | ---: | ---: | ---: | ---: |
| Python / MPS | 1543.3 ms | 26.0 / 69.4 ms | 26.8 items/s | 579.9 MB |
| Core ML / `.cpuOnly` | 386.1 ms | 17.8 / 47.8 ms | 42.9 items/s | 165.7 MB |
| Core ML / `.cpuAndGPU` | 477.5 ms | 158.9 / 897.1 ms | 4.2 items/s | 444.8 MB |
| Core ML / `.all` | 579.8 ms | 18.5 / 458.8 ms | 14.0 items/s | 558.1 MB |

The `.cpuOnly` public result is promising; `.cpuAndGPU` and `.all` have materially worse tail behavior. The generated package is 132,986,889 bytes. These small public-fixture measurements do not override the private retrieval gate.

## Stop condition

The required owner-only confirmation created a new `0700` private state area and stopped when its bounded baseline was incomplete/stale, before native enrichment or evaluation. No private vector, query, rank, path, or item-level evidence entered Git or this record. The partial state and any detailed local report remain owner-only. Re-run from a complete, unchanged bounded baseline before reopening the adoption decision.

