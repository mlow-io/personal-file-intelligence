# Local model inventory

**Observed:** 2026-08-29

**Scope:** bounded, read-only inspection of standard Hugging Face, Ollama, LM Studio, PyTorch/MLX, Core ML, llama.cpp, Diffusers, `~/Models`, PFI providers, and `~/Developer` locations. It did not crawl iCloud Drive, personal media, Downloads, or arbitrary home-directory contents.

## Headline

This Mac already has two viable offline text-embedding baselines with complete weights:

1. **BAAI BGE Small EN v1.5** (128 MB) and **BGE Base EN v1.5** (419 MB).
2. **Google EmbeddingGemma 300M** (two separate ~1.2 GB Hugging Face variants).

It also has MiniLM and GTE Small, two CLIP visual-embedding models, an NSFW image classifier, and MLX-native Qwen/Llama instruction models. There are **no discovered Core ML `.mlmodel`, `.mlpackage`, or compiled `.mlmodelc` model assets** in the inspected standard locations, and no locally installed Ollama model store. The Mac is Apple silicon (`arm64`) with 16 GB unified memory; PyTorch MPS and MLX GPU are available.

## Complete weights

Paths name the Hugging Face repository cache root; its `snapshots/<revision>` child contains the consumable checkout. Size is physical cache usage for that repository, not an inference-memory estimate.

| Model / family | Exact cache path and revision(s) | Format / likely runtime | Disk | Likely capability |
|---|---|---:|---:|---|
| BAAI BGE Small EN v1.5 | `~/.cache/huggingface/hub/models--BAAI--bge-small-en-v1.5/snapshots/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` | `model.safetensors`, Transformers / SentenceTransformers / PyTorch MPS | 128 MB | Text embedding (384 dimensions) |
| BAAI BGE Base EN v1.5 | `~/.cache/huggingface/hub/models--BAAI--bge-base-en-v1.5/snapshots/a5beb1e3e68b9ab74eb54cfd186867f64f240e1a` | `model.safetensors`, Transformers / SentenceTransformers / PyTorch MPS | 419 MB | Text embedding (768 dimensions) |
| Google EmbeddingGemma 300M | `~/.cache/huggingface/hub/models--google--embeddinggemma-300m/snapshots/64614b0b8b64f0c6c1e52b07e4e9a4e8fe4d2da2` and `57c266a740f537b4dc058e1b0cda161fd15afa75` | `model.safetensors` plus SentenceTransformers pooling/dense heads; Transformers / PyTorch MPS candidate | 1.2 GB | Text embedding (Gemma3 text backbone, 768 hidden size) |
| Google EmbeddingGemma 300M QAT Q8_0 source | `~/.cache/huggingface/hub/models--google--embeddinggemma-300m-qat-q8_0-unquantized/snapshots/319b6081d73143beb0d5ce16bd4173e0d7e5301a` | `model.safetensors`; model-card-specific QAT source, not an MLX/Core ML artifact | 1.2 GB | Text embedding challenger |
| all-MiniLM-L6-v2 | `~/.cache/huggingface/hub/models--sentence-transformers--all-MiniLM-L6-v2/snapshots/c9745ed1d9f207416be6d2e6f8de32d1f16199bf` | `model.safetensors`, SentenceTransformers / PyTorch MPS | 87 MB | Lightweight text embedding |
| GTE Small | `~/.cache/huggingface/hub/models--thenlper--gte-small/snapshots/17e1f347d17fe144873b1201da91788898c639cd` | `model.safetensors`, Transformers / PyTorch MPS | 65 MB | Lightweight text embedding |
| OpenAI CLIP ViT-B/32 | `~/.cache/huggingface/hub/models--openai--clip-vit-base-patch32/snapshots/3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268` and `37000f5cdccec47a3f6f83142bff131370757470` | `pytorch_model.bin` and `model.safetensors`, Transformers / PyTorch MPS | 1.1 GB | Image/text embedding (512 projection dimensions); two cached revisions/formats |
| LAION CLIP ViT-B/32 | `~/.cache/huggingface/hub/models--laion--CLIP-ViT-B-32-laion2B-s34B-b79K/snapshots/1a25a446712ba5ee05982a381eed697ef9b435cf` | `open_clip_model.safetensors`, OpenCLIP / PyTorch MPS | 577 MB | Image/text embedding |
| Falconsai NSFW image detection | `~/.cache/huggingface/hub/models--Falconsai--nsfw_image_detection/snapshots/04367978d3474804ab1a00a9bd6548b741764069` | `model.safetensors`, ViT classifier / Transformers / PyTorch MPS | 327 MB | Image safety classification |
| BERT Base Uncased | `~/.cache/huggingface/hub/models--bert-base-uncased/snapshots/86b5e0934494bd15c9632b12f734a8a67f723594` | PyTorch `pytorch_model.bin`, Transformers / PyTorch MPS | 421 MB | General text encoder; not a tuned embedding provider without an explicit pooling/training choice |
| MLX Qwen3 4B Instruct 2507, 5-bit | `~/.cache/huggingface/hub/models--mlx-community--Qwen3-4B-Instruct-2507-5bit/snapshots/6c59277e691becfe4b9df701d158750d69f55f63` | MLX `model.safetensors`, 5-bit group quantization | 2.6 GB | Local text LLM / agent or summarizer; not an embedding model |
| MLX Llama 3.2 3B Instruct, 4-bit | `~/.cache/huggingface/hub/models--mlx-community--Llama-3.2-3B-Instruct-4bit/snapshots/7f0dc925e0d0afb0322d96f9255cfddf2ba5636e` | MLX `model.safetensors`, 4-bit group quantization | 1.7 GB | Local text LLM / agent or summarizer; not an embedding model |
| MLX Kokoro 82M BF16 | `~/.cache/huggingface/hub/models--mlx-community--Kokoro-82M-bf16/snapshots/a71e4d38b236d968966a2002c4c895dbd12b1c3c` | MLX safetensors / voice assets | 345 MB | Text-to-speech |
| MeloTTS English | `~/.cache/huggingface/hub/models--myshell-ai--MeloTTS-English/snapshots/bb4fb7346d566d277ba8c8c7dbfdf6786139b8ef` | PyTorch `checkpoint.pth` | 198 MB | Text-to-speech |
| MobileNetV3 Small ImageNet | `~/.cache/huggingface/hub/models--timm--mobilenetv3_small_100.lamb_in1k/snapshots/d7524a15e4fc55389fa226e9dbcbe6cc26ffa598` | timm `model.safetensors` / PyTorch MPS | 9.8 MB | General image classification |
| EfficientNetV2-S ImageNet | `~/.cache/huggingface/hub/models--timm--tf_efficientnetv2_s.in21k_ft_in1k/snapshots/ea9abc143ea2b9d8e1ec1de277bce02149b9cf0e` | timm `model.safetensors` / PyTorch MPS | 83 MB | General image classification |

## Partial, duplicate, or configuration-only entries

These are not independently usable model-weight installations and should not be scheduled as providers until their missing weight shards are restored or downloaded.

| Entry | Path | Observation |
|---|---|---|
| Local EmbeddingGemma working copies | `~/Models/embeddinggemma-300m`, `~/Models/embeddinggemma-300m-bf16`, `~/Models/embeddinggemma-300m-8bit` | 56 MB / 38 MB / 38 MB respectively. They contain tokenizer/config and small dense heads or index manifests, but no primary model weight/shard; they are incomplete copies, not separate usable models. |
| MLX-community EmbeddingGemma refs | `~/.cache/huggingface/hub/models--mlx-community--embeddinggemma-300m-bf16` and `...embeddinggemma-300m-8bit` | 4 KB refs only; no snapshot/weights downloaded. |
| Base BERT multilingual and language BERT caches | `~/.cache/huggingface/hub/models--bert-base-multilingual-uncased`, `...dbmdz--bert-base-french-europeana-cased`, `...dccuchile--bert-base-spanish-wwm-uncased`, `...kykim--bert-kor-base`, `...tohoku-nlp--bert-base-japanese-v3` | 236 KB–2.5 MB each; tokenizer/config only, no weights. |
| Prince Canuma Kokoro | `~/.cache/huggingface/hub/models--prince-canuma--Kokoro-82M` | 2 MB voice/config fragments only; no complete base TTS model. |

## Runtime and deployment facts

- Hardware: `arm64` Apple silicon, 16 GB unified memory, macOS 26.6.2.
- Installed Python stack: PyTorch 2.7.1 with MPS available, MLX 0.29.1 (default GPU device), `mlx_lm`, Transformers, SentenceTransformers, ONNX Runtime, and `coremltools`.
- Swift 6.3.3 is available. Existing PFI Swift packages are Apple Vision OCR and sensitive-content providers, not embedding providers.
- No discovered Core ML model assets. The installed BGE and EmbeddingGemma safetensors are **not** directly loadable by Core ML. A Core ML deployment requires a pinned conversion/export and tokenizer/parity tests; Core ML is the native production route after qualification, not a property of the present cache.
- MLX is the most direct Apple-silicon runtime for the two installed MLX LLMs. For BGE/EmbeddingGemma, the immediately runnable reference path is Python + Transformers/SentenceTransformers on MPS. An MLX conversion or Core ML export should be a separate, measured provider release.
- Direct Metal/MPS does not consume an interchangeable model format by itself; it is an execution API. It should not be the first provider implementation.

## Other checked stores

- Hugging Face cache: 10 GB total; listed above.
- Ollama CLI exists but its server/app was unavailable; no model inventory could be queried and no `~/.ollama` store was present in the checked location.
- LM Studio application-support data was 2.2 MB and contained application/cache state only, not model weights.
- No model files were found in the checked PyTorch hub, llama.cpp, Diffusers, Core ML, PFI provider, or `~/Developer` locations.

## M9 selection and native-runtime gate

The private Phase-2 comparison selected the already-downloaded **BGE Small** release as the text-retrieval reference. EmbeddingGemma remains an evaluated challenger but is not a Phase-3 conversion target, and BGE Base is not being introduced. Phase 3 may export only the pinned BGE Small artifact and must compare tokenizer/output parity, retrieval behavior, speed, memory, and compute policies against Python/MPS before any native-runtime adoption.

Core ML is not selected on principle. The M9 public native gate passed for one external generated BGE package, with requested `.cpuOnly` showing lower public-fixture latency and memory than Python/MPS; `.cpuAndGPU` and `.all` had worse tail latency. The required owner-only retrieval confirmation stopped on incomplete/stale baseline input before native enrichment, so **Python/MPS remains the selected provider**. The generated package and owner-only evidence remain outside Git; see [`../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md`](../evaluations/M9_COREML_NATIVE_RUNTIME_2026-09-03.md). MLX and direct Metal are not additional Phase-3 lanes.

The 16 GB unified-memory ceiling argues against simultaneously keeping Qwen3, a large visual model, and an embedding model resident. PFI should run a single embedding worker by default, commit each bounded batch through the ledger engine, and unload on interactive-pressure or after idle time.

## Method and caveats

Commands used were bounded `du`, `find`, `stat`, `jq`, runtime import checks, and `ollama list` against the paths named in scope. Hugging Face snapshots commonly hard-link or symlink into a blob store; repository `du` sizes avoid double-counting one revision’s links, but two different repositories may still represent duplicate model content. This is an inventory, not a load/inference/parity test, and it does not establish license suitability or Core ML convertibility.
