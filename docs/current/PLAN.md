# Active M12 Product-surface Decision Plan

**Status:** Complete — await separately authorized read-only adapter work

**Updated:** September 3, 2026

**Branch:** `m9-coreml-runtime-qualification`

**Goal:** Choose the first client surface from implemented workflow evidence,
without implementing a client or changing the headless engine.

The M12 decision is recorded in
[`../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md`](../evaluations/M12_PRODUCT_SURFACE_DECISION_2026-09-03.md).
This is the only active checklist; the implemented technical authority remains
[`../ARCHITECTURE.md`](../ARCHITECTURE.md).

## Decision

PFI selects a read-only MCP adapter as the first product surface because the
only proven workflows are Codex/Claude operations through `bin/pfi` and four
skills. No owner visual-review evidence establishes a native client as the
more valuable first surface.

## Recorded acceptance

- [x] Audit the implemented CLI, skills, M10 public acceptance, and M11
  deferrals against the M12 choice.
- [x] Select the read-only MCP adapter sequence and define its scope,
  exclusions, and later success gate.
- [x] Preserve headless operation and all existing ledger, capability,
  journaling, recovery, and undo boundaries; add neither a client nor an ADR.

Acceptance: the decision names the next sequence and is supported by the
canonical evidence record. It makes no claim that an MCP adapter exists or
that a visual review client is unnecessary forever.

## Later adapter gate

Before implementation, authorize a dedicated gate that maps only existing
read-only inspection operations one-to-one, retains bounded JSON/cursors and
stable handles, uses no direct SQLite access, and proves zero ledger or
filesystem mutation. It must exclude any approval or execution capability.

## Explicit deferrals

- MCP server implementation, a native/menu-bar/SwiftUI client, client-owned
  state, database schema changes, and direct SQLite access.
- Any ledger or filesystem write, including indexing, enrichment, selection or
  proposal creation, approvals, apply, and undo.
- Owner visual-review work, M10 archive pilot, M11 visual/page/sensitive/video
  work, managed-vault mode, and commercial packaging.

## Validation commands

```sh
python3 - <<'PY'
from pathlib import Path

for path in Path("docs").rglob("*.md"):
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if "](" not in line:
            continue
        for target in (part.split(")", 1)[0] for part in line.split("](")[1:]):
            if "://" not in target and not target.startswith("#"):
                assert (path.parent / target.split("#", 1)[0]).exists(), (path, target)
PY
git diff --check
git status --short
```
