---
name: pfi-cluster-files
description: Compare bounded, versioned file cluster configurations over PFI evidence; inspect representatives, append interpretations or revisions, request targeted enrichment, and compile immutable selections without filesystem mutation.
---

# PFI Cluster Files

Use `bin/pfi` (or `~/personal-file-intelligence/bin/pfi`). Clustering is a
derived, read-only ledger operation. It does not authorize an organization
proposal, capability, source-path mutation, overwrite, or deletion.

## Start with intent, not algorithms

Before a first cluster run, ask the owner four plain-language questions:

1. What should these groups help decide or understand?
2. Should there be a few broad themes, a practical middle ground, or many fine distinctions?
3. Which signals are useful here: document meaning, visual similarity, names/dates, or duplicate detection?
4. Should unclear files be isolated rather than forced into a group?

If the owner delegates the choice, state that you will compare a small
broad/balanced/fine matrix under one immutable selection. Do not ask for model
or graph terminology.

## Workflow

1. Inspect `pfi roots`, `pfi status`, `pfi summary selection SELECTION_ID`,
   `pfi duplicates`, and `pfi evidence-coverage WORKFLOW --compact` before
   requesting new evidence. Use `--cursor`, `--limit`, and `--max-bytes` on
   compact output; do not request every file just to assess readiness.
 Reconcile through `pfi index` only when the selected root is materially
  stale.
2. Create or reuse an immutable selection through
   `pfi query-run QUERY.json --compact --limit 25 --max-bytes 16384`, search,
   or `pfi selection-create`. The compact query result returns the immutable
   selection handle and relative-path page without duplicating the absolute
   path manifest. Do not pass source paths to clustering.
3. Start from a checked-in ClusterSpec v1 example in
   `examples/clustering/`: `exact-duplicates`, `near-duplicates`,
   `vector-broad`, `vector-balanced`, `vector-fine`, `text-segment`, `visual`,
   or `late-fusion`. Replace only `selection_id` and, for vector examples, the
   pinned `release_id`; keep explicit `limits`. `pfi cluster-run --help` also
   names these examples and the complete schema location. Use
   `exact_components` only for byte-identical copies,
   `near_components` only for current verified perceptual relationships, and
   a pinned release with `vector_communities`/`vector_density` for semantic or
   visual evidence. Use `late_fusion` only when at least two independent
   signals are genuinely useful.
4. Run `pfi cluster-run SPEC.json`; inspect `pfi cluster-summary RUN_ID` before
   `pfi cluster-show RUN_ID --group GROUP_ID`. Summaries expose exemplars,
   boundaries, noise, validation, and cursors. Do not load every membership
   row into context.
5. When choice is delegated, use `pfi cluster-compare CANDIDATES.json` with no
   more than the declared candidate ceiling. Its recommendation is a
   diagnostic—not a semantic truth. Confirm usefulness from representatives,
   ambiguity, and the owner objective.
6. Append agent labels with `pfi cluster-interpretation-import`. Agent-suggested
   records require provider/model/version provenance. Owner-confirmed labels
   append a superseding record; they never erase the suggestion. Keep labels
   grounded in representative files and record alternatives or missing evidence.
7. For uncertainty, use `pfi cluster-selection RUN_ID --mode ambiguous` or
   `--mode noise` to make an immutable targeted-enrichment selection. Send it
   through the existing `external-agent` workflow/job boundary and import only
   schema-validated attributable evidence. Do not create a new agent manifest.
8. Use `pfi cluster-revision-import` for a reviewed merge, split, exclusion, or
   relabel. A reweight must give an explicit compatible rerun spec; completed
   memberships are never edited in place.
9. Use `pfi cluster-selection RUN_ID --group GROUP_ID` to hand a chosen group
   to `pfi-organize-files` only for a shadow organization plan and explicit
   human review. Stop before proposal approval or execution.

For a fresh ledger, `pfi bootstrap --compact --limit 50 --max-bytes 16384`
pages registered workflows, policies, providers, taxonomies, and releases by
stable handles. It is safe to repeat; use its cursor rather than expanding
configuration files or recreating a private manifest.

## Bounds and interpretation rules

- Always set item, vector-byte, neighbor, comparison, runtime, and candidate
  ceilings. A refusal is a safe result; narrow the immutable selection or make
  an explicit larger request rather than bypassing it.
- Vector inputs must be current for each file used and have compatible pinned
  dimensions. `embedding.text.segment` is accepted through a temporary,
  l2-normalized mean centroid per file; all segment bytes and immutable
  locators are pinned, while no duplicate text or file vector is stored.
  Missing compatible vectors are exposed as unavailable/noise, not guessed;
  incompatible dimensions fail closed. Do not compare candidates across
  different selections or evidence releases.
- Exact content and inferred visual/embedding similarity have different
  authority. Never describe an inferred group as duplicate identity.
- Treat cohesion, separation, comparison score, and cross-candidate membership
  stability as diagnostics only.
  `labelability` and potential organization value require an attributable
  agent/owner interpretation.
- Clustering persists no source text, image bytes, or dense all-pairs matrix.
  Keep explanation and enrichment requests compact and source-bound.
