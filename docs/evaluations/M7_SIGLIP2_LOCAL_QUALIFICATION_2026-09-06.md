# M7 SigLIP2 local qualification — stopped

The sole authorized model acquisition was `google/siglip2-base-patch16-224`
at `75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2`, downloaded into an external
temporary cache. It was then run offline only. The external artifact manifest
contains nine files, 1,539,458,338 bytes, and aggregate SHA-256
`b0da4df4cfbe388d84dbd5fc8be8c5f7e4704352a984b52abe2d65c58f78b2e3`.
No model artifacts, corpus files, vectors, item judgments, or SQLite state are
in Git.

The new persistent JSONL worker announced the pinned model/revision, 768
dimensions, 224 input, processor contracts, L2 normalization, and local
Transformers runtime. One MPS process served 12 generated non-personal images
in three capped batches and then shut down. It loaded once (3,000 ms), reported
991 MiB ready RSS, processed warm batches in 100 and 79 ms (the first batch was
723 ms), produced 36,864 vector bytes, and observed zero swap. A 16 GiB
interactive safety gate of <= 3 GiB worker RSS was met. No ledger was opened.

However, the deliberately simple public/generated text-to-image probe achieved
only Recall@3 = 0.50 (2/4): `invoice document` and `computer dashboard` hit;
`orange circle` and `blue triangle` did not. This misses the predeclared
minimum 0.75 retrieval gate. The experiment therefore stops here: SigLIP2 is
not registered as a default local visual release, no claim is made for grouping
or late fusion quality, and no challenger was downloaded.
