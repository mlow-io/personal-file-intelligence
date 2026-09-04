# Provider Add-ins

Providers are evidence-producing add-ins, not filesystem plugins. They cannot receive mutation authority through the provider interface.

## Provider manifest

Register JSON with `provider-load`:

```json
{
  "provider_id": "my-document-model",
  "display_name": "My local document model",
  "adapter": "command-json",
  "capabilities": [{"kind": "classification.document", "local": true}],
  "config": {
    "command": ["/absolute/venv/bin/python", "/absolute/worker.py"],
    "timeout_seconds": 120
  }
}
```

The command is an argument array executed without a shell. Treat registering it as trusting local code. Provider capabilities are checked against every job item before job creation.

Bundled providers may set `"repository_relative": true`; in that case only the first command element is resolved from the repository root. This keeps checked-in Swift/Python runners portable while retaining argument-array execution without a shell.

## Standard input

One JSON object supplies `job_item_id`, stable `file_id`, absolute and relative paths, MIME type, byte size, optional content hash, requested evidence `kind`, and workflow requirement/configuration. Paths belong only to the explicitly selected root.

## Standard output

Return one JSON object with object `payload`, plus model/version, status, and confidence when meaningful:

```json
{
  "model": "my-model-id",
  "version": "weights-or-prompt-version",
  "status": "completed",
  "confidence": 0.92,
  "payload": {"label": "receipt", "labels": ["finance"]}
}
```

Nonzero exit, timeout, invalid JSON, or invalid payload records a failed attempt and follows the escalation policy. An ambiguous status or `payload.decision` of `ambiguous` advances tiers. Low confidence advances when the tier defines a higher minimum.

## Other adapters

- `builtin-text` invokes bundled plain/PDF/DOCX extraction.
- `builtin-media` creates local normalized thumbnails and deterministic dHash/pHash evidence.
- `builtin-sensitive-consensus` accepts a final sensitive classification only when two declared local inputs agree; otherwise it emits ambiguity for policy escalation.
- `external-agent` emits bounded requests for Codex, Claude, a VLM, or human review and waits for `job-result-import` JSONL.

The bundled `apple-vision-ocr` command provider is a Swift package. Its runner builds a cached release executable, uses structured `RecognizeDocumentsRequest` on macOS 26+, and falls back to `VNRecognizeTextRequest` on older supported systems. For a scan-only PDF it opens the original locally, rasterizes one page at a time into a private temporary directory, enforces the configured page/pixel/character limits, deletes each render after recognition, and returns page-to-character locators in the OCR evidence. It never changes the source PDF.

`tesseract-pdf-ocr` is the local evaluation baseline for the same scan-only-PDF
contract. It uses Poppler to render one page at a time and Tesseract to produce
text and word-confidence evidence. It is not a fallback or selected OCR route;
the two local providers must be compared on a frozen set before either is
chosen.

PFI has no direct cloud providers, credentials, or automatic cloud escalation. `external-agent` is the sole external path: an owner-directed agent or human receives only an explicitly exported bounded request and returns JSONL through `job-result-import`. If that reviewer uses a cloud model, the returned evidence must name its scope and privacy treatment; PFI neither dispatches the upload nor grants the evidence filesystem authority.

The sensitive-media workflow deliberately uses different model families: Apple’s system Sensitive Content Analysis and a pinned local ViT. Apple’s API is boolean-only and returns no calibrated score; it is unavailable when the OS analysis policy is disabled. Those limitations are persisted in its payload and are reasons to escalate, not to infer safety. The ViT thresholds are candidates until benchmarked on the owner’s corpus.

Use `examples/providers/keyword-document.provider.json` as a runnable skeleton. It is deliberately a trivial rules example, not a production classifier.
