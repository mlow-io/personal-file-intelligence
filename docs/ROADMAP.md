# Roadmap and Current Limits

## Current v0.2 foundation

The usable headless system now covers selected-root identity, hashing and extraction, workflow-specific evidence readiness, provider/escalation jobs, corrections/provenance/relationships, typed queries and organization rules, shadow evaluation, and capability-bound move/copy/quarantine transactions. Codex and Claude use the same CLI, skills, ledger, and safety boundary.

## Near term: use it before broadening it

1. Pilot one intentionally bounded personal folder and log actual search, classification, and organization requests.
2. Build a private evaluation corpus for document labels, sensitive media, visual similarity, and OCR failure cases.
3. Add provider manifests for the models that win measured accuracy/latency/cost tests; do not hard-wire them into the ledger.
4. Add perceptual hashing and image-text embeddings as evidence/relationship providers.
5. Add privacy-preserving thumbnails/contact sheets and redacted external-agent exports.
6. Add a background worker only when synchronous job friction is demonstrated.

## Productization path

1. Stabilize the CLI and JSON schemas through personal use.
2. Add a small MCP server exposing bounded index/search/coverage/job/spec/proposal/transaction tools. MCP remains an adapter and cannot become state authority.
3. Integrate the same domain contracts into a native SwiftUI control plane: root permissions, search, evidence inspector, job progress, proposal review, capability confirmation, recovery, and menu-bar entry.
4. Add managed-vault mode only for media workflows that benefit from protected content-addressed originals and logical assets.
5. Measure product value around repeated retrieval, avoided reprocessing, organization time saved, false-action prevention, and privacy/local-compute share.

## What not to build yet

- A second database or skill per model
- A general autonomous shell agent
- A custom vector database before personal-scale brute force fails
- Whole-Mac unattended indexing
- Permanent purge or Photos-library mutation
- A large Swift UI that duplicates unsettled Python business logic
- “AI organization” that cannot explain evidence, selection, plan, and approval provenance

## Known limitations

- Rename continuity is best effort and hard links are not fully modeled.
- Text extraction covers plain text, PDF through `pdftotext`, and DOCX.
- Vector retrieval is brute-force and aimed at a personal corpus.
- Image/safety model IDs and thresholds remain deliberately unselected pending evaluation.
- External-agent requests currently expose local absolute paths.
- Workers run synchronously; partial transaction recovery is inspect/undo/replan rather than forward resume.
- `command-json` providers are trusted local code, not a sandbox boundary.
- There is no raw delete, permanent purge, native UI, background daemon, or MCP adapter yet.
