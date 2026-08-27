# Roadmap and Current Limits

## Current v0.2 foundation

The usable headless system now covers selected-root identity, hashing and extraction, workflow-specific evidence readiness, provider/escalation jobs, corrections/provenance/relationships, typed queries and organization rules, shadow evaluation, and capability-bound move/copy/quarantine transactions. Codex and Claude use the same CLI, skills, ledger, and safety boundary.

## Near term: harden it, then use it before broadening it

1. Implement the M8.1 safe-indexing foundation: scan generations, partial-scan semantics, incremental hashing, stale-read rejection, and iCloud hydration policy.
2. Add shared JSON Schemas, immutable workflow releases, content-scoped byte evidence, and one atomic engine-owned evidence-completion path.
3. Add resource profiles, byte-bounded queues, memory/thermal admission, complexity ceilings, and bounded image/document decode.
4. Add compact summary/cursor tools and prove idempotency, interruption recovery, and bounded memory on a disposable stress corpus.
5. Pilot one intentionally bounded personal folder and log actual search, classification, and organization requests.
6. Build private evaluation sets for document labels, sensitive media, visual similarity, and OCR failure cases.
7. Add persistent local-model workers, benchmark the pinned Nomic and SigLIP2 candidates, and select models through recorded scorecards.
8. Add privacy-preserving contact sheets and redacted external-agent exports.
9. Add `RunSpec` orchestration; defer a background daemon until synchronous/persistent-worker friction is measured.

## Productization path

1. Stabilize the CLI and JSON schemas through personal use.
2. Add a small MCP server exposing bounded index/search/coverage/job/spec/proposal/transaction tools. MCP remains an adapter and cannot become state authority.
3. Integrate the same domain contracts into a native SwiftUI control plane: root permissions, search, evidence inspector, job progress, proposal review, capability confirmation, recovery, and menu-bar entry.
4. Add managed-vault mode only for media workflows that benefit from protected content-addressed originals and logical assets.
5. Measure product value around repeated retrieval, avoided reprocessing, organization time saved, false-action prevention, and privacy/local-compute share.

## What not to build yet

- A second database or skill per model
- A general autonomous shell agent
- A general DAG language or distributed scheduler
- A custom vector database before personal-scale brute force fails
- Whole-Mac unattended indexing
- Permanent purge or Photos-library mutation
- A large Swift UI that duplicates unsettled Python business logic
- “AI organization” that cannot explain evidence, selection, plan, and approval provenance

## Known limitations

- Rename continuity is best effort and hard links are not fully modeled.
- Text extraction covers plain text, PDF through `pdftotext`, and DOCX.
- Vector retrieval is brute-force and aimed at a personal corpus.
- Scan disappearance semantics, content-level evidence reuse, and provider completion atomicity still require M8.1 hardening.
- Near-duplicate matching is currently pairwise and must gain a comparison budget before broad use.
- Resource admission and agent-output pagination are not yet enforced centrally.
- Image/safety model IDs and thresholds remain deliberately unselected pending evaluation.
- External-agent requests currently expose local absolute paths.
- Workers run synchronously; partial transaction recovery is inspect/undo/replan rather than forward resume.
- `command-json` providers are trusted local code, not a sandbox boundary.
- There is no raw delete, permanent purge, native UI, background daemon, or MCP adapter yet.
