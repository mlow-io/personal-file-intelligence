# Roadmap and Current Limits

## Current v0.1

The kit can index one or more explicitly selected roots, extract common text, import arbitrary evidence, optionally embed text or run image classifiers, search, save selections, and execute reviewed same-root moves.

## Next practical milestones

1. Build a private evaluation corpus before selecting safety and image-embedding models.
2. Add a native Swift Vision OCR worker that emits the evidence JSON contract.
3. Add an image-text embedding worker and brute-force retrieval.
4. Add perceptual hashes and an explicit relationship table.
5. Add contact-sheet generation for bounded VLM review.
6. Add quarantine as a distinct transaction action.
7. Add resumable worker jobs with per-item attempts and cancellation.
8. Add a small MCP adapter only after the CLI contracts survive real use.
9. Add a RoteOrganizerMac import/adapter after its active UI horizon is complete.

## Known limitations

- Rename continuity is best effort and does not yet model hard links fully.
- Text extraction covers plain text, PDF through `pdftotext`, and DOCX.
- Vectors are brute-force and intended for a personal corpus, not a server-scale index.
- ML extras are intentionally not installed or downloaded automatically.
- Sensitive-media model IDs and thresholds are not selected until evaluated.
- Moves must remain within one registered root and cannot overwrite.
- Partial transaction recovery is recorded but not yet automatically resumed.
- There is no raw delete, permanent purge, Photos-library mutation, or video analysis.

