"""Versioned Phase 1 agent-facing contract: capabilities, context, explain.

This module is the single authority for what an agent may do with pfi.  It
derives everything from existing durable state, never walks the filesystem,
and never authorizes anything.  The contract is versioned by
``AGENT_SCHEMA_VERSION`` plus the ``agent-*.v1.json`` schemas; commands are
stable names that a Phase 2 task facade will fill in.

Case state derivation (durable state only; first match wins)::

    abandoned         cases.status = 'abandoned'
    completed         cases.status = 'completed'
    applied           a linked transaction exists whose state is not 'undone'
    undone            every linked transaction has state 'undone'
    plan_compiled     a proposal is linked (no persisted preflight verdict
                      exists yet, so a linked proposal cannot derive
                      ready_for_review; the review task verb runs the live
                      preflight instead)
    selection_ready   a selection is linked
    inspected         a pipeline-run is linked, or any admitted case root has
                      a finished scan (state 'complete' or 'partial')
    new               otherwise: no admitted root scan yet
    open              reserved fallback for unrecognized durable shapes
                      (currently unreachable; kept in the contract for
                      forward compatibility)

Output envelopes are serialized as compact canonical JSON with exactly one
trailing newline; ``byte_count`` is the serialized JSON length in bytes
without that newline, and the final stdout bytes always respect max_bytes.
"""

from __future__ import annotations

from typing import Any

from .cases import _case_row
from .db import Ledger
from .reviews import TERMINAL_DISPOSITIONS, review_counts, review_inbox
from .summaries import _decode_cursor, _encode_cursor
from .util import canonical_json


AGENT_SCHEMA_VERSION = 1
AGENT_COMMANDS = ("capabilities", "context", "explain")

DEFAULT_CONTEXT_MAX_BYTES = 12_000
MIN_ENVELOPE_BYTES = 4_096
MAX_ENVELOPE_BYTES = 1_048_576
DECISION_SAMPLE_LIMIT = 10
WARNING_LIMIT = 8
UNRESOLVED_FALLBACK = "use low-level commands; see pfi <cmd> --help"


class PFIError(RuntimeError):
    """Stable, recoverable agent-contract failure with a registered code."""

    def __init__(
        self, code: str, message: str | None = None, recovery: str | None = None
    ) -> None:
        entry = ERROR_CODES.get(code)
        if entry is None:
            code = "PFI_INTERNAL_ERROR"
            entry = ERROR_CODES[code]
        self.code = code
        self.message = str(message) if message is not None else entry["summary"]
        self.recovery = entry["recovery"] if recovery is None else str(recovery)
        super().__init__(f"{self.code}: {self.message}")


ERROR_CODES: dict[str, dict[str, Any]] = {
    "PFI_CASE_NOT_FOUND": {
        "summary": "No case exists with the given case handle.",
        "detail": (
            "The case_id does not match any durable case envelope. Case handles "
            "are minted by case-create and are never renamed or renumbered."
        ),
        "recovery": "pfi status",
    },
    "PFI_CASE_TERMINAL": {
        "summary": "The case is completed or abandoned and cannot accept more work.",
        "detail": (
            "Terminal cases refuse new links, review work, and resume events; "
            "completed and abandoned have no outgoing status transitions."
        ),
        "recovery": "pfi case-create <case-spec.v1.json>",
    },
    "PFI_ROOT_NOT_FOUND": {
        "summary": "No root exists with the given root handle.",
        "detail": "The root_id does not match any registered root in the ledger.",
        "recovery": "pfi roots",
    },
    "PFI_NOT_INITIALIZED": {
        "summary": "The state directory has no initialized ledger.",
        "detail": (
            "The agent contract commands require an initialized ledger database "
            "in the configured state directory."
        ),
        "recovery": "pfi init",
    },
    "PFI_INVALID_ARGUMENT": {
        "summary": "An argument was missing, malformed, or out of range.",
        "detail": (
            "The command received an argument that fails its documented type or "
            "range contract."
        ),
        "recovery": "pfi <command> --help",
    },
    "PFI_UNSUPPORTED_INTENT": {
        "summary": "The intent is not part of the versioned intent set.",
        "detail": (
            "Intents are fixed by the agent contract: organize, enrich, cluster, "
            "and search."
        ),
        "recovery": "pfi capabilities",
    },
    "PFI_UNSUPPORTED_OPERATION": {
        "summary": "The operation exists in the contract but is not supported by this build.",
        "detail": (
            "Operations are advertised through capabilities. Unsupported task "
            "verbs must not be invoked; use the low-level commands instead."
        ),
        "recovery": "pfi capabilities",
    },
    "PFI_OUTPUT_TOO_LARGE": {
        "summary": "The bounded envelope cannot fit within the requested byte ceiling.",
        "detail": (
            "Even the minimal envelope with every bounded detail array emptied "
            "exceeds max_bytes."
        ),
        "recovery": "pfi context --case <id> --max-bytes 131072",
    },
    "PFI_STATE_MISMATCH": {
        "summary": "The case is not in the state required for this operation.",
        "detail": (
            "The operation precondition, derived from durable case links and "
            "scans, does not currently hold."
        ),
        "recovery": "pfi context --case <id>",
    },
    "PFI_PLAN_HASH_MISMATCH": {
        "summary": "The supplied plan hash does not match the proposal's exact plan.",
        "detail": (
            "Capabilities are bound to one exact plan hash; a mismatch means the "
            "proposal changed or the hash was copied incorrectly."
        ),
        "recovery": "pfi proposal-show <proposal_id>",
    },
    "PFI_APPROVAL_REQUIRED": {
        "summary": "The operation needs a persisted single-use capability.",
        "detail": (
            "Execution requires an approval bound to the exact plan, effects, "
            "actor, root, limits, and expiration."
        ),
        "recovery": "pfi approval-create <proposal_id> --plan-hash <hash> --effect <effect>",
    },
    "PFI_SOURCE_CHANGED": {
        "summary": "A source file changed after the evidence or plan was derived.",
        "detail": (
            "The durable identity of a source no longer matches the state the "
            "derived work assumed."
        ),
        "recovery": "pfi impact-report",
    },
    "PFI_PERMISSION_DENIED": {
        "summary": "The operating system refused a filesystem access.",
        "detail": (
            "A read or mutation was denied by file permissions or ownership; pfi "
            "never overrides permissions."
        ),
        "recovery": None,
    },
    "PFI_DESTINATION_COLLISION": {
        "summary": "A proposed destination already exists.",
        "detail": (
            "An effect would overwrite or shadow an existing path, and pfi never "
            "overwrites."
        ),
        "recovery": "pfi proposal-preflight <proposal_id>",
    },
    "PFI_PACKAGE_PROTECTED": {
        "summary": "The plan would split a macOS package bundle.",
        "detail": (
            "Files inside a package (such as an .app bundle) are protected as a "
            "unit; no piecemeal move, copy, or trash of package members is "
            "compiled or executed."
        ),
        "recovery": "pfi review --case <case_id>",
    },
    "PFI_PREFLIGHT_FAILED": {
        "summary": "Proposal preflight found a blocking problem.",
        "detail": (
            "Preflight revalidates a plan without mutation; failures must be "
            "resolved before any capability is minted."
        ),
        "recovery": "pfi proposal-preflight <proposal_id>",
    },
    "PFI_CURSOR_INVALID": {
        "summary": "The continuation cursor is malformed or not usable.",
        "detail": (
            "Cursors are opaque tokens returned by a previous envelope of the "
            "same view; restart the view without a cursor."
        ),
        "recovery": "pfi context --case <id>",
    },
    "PFI_INTERNAL_ERROR": {
        "summary": "An unexpected internal failure occurred.",
        "detail": (
            "The failure is not part of the stable contract; report the command "
            "and its inputs."
        ),
        "recovery": None,
    },
}


# The one operation registry. Phase 2 turned on every task verb except
# enrich (its orchestration lands later); nothing else may change without
# a new schema version.
OPERATIONS: dict[str, dict[str, Any]] = {
    "context": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": False,
        "description": "Return the bounded agent context envelope for one case.",
    },
    "capabilities": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": False,
        "description": "List supported operations and per-intent readiness.",
    },
    "explain": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": False,
        "description": "Explain one stable PFI_* error code.",
    },
    "start": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Create a durable case from an owner objective.",
    },
    "inspect": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Admit case roots and inventory them without mutating files.",
    },
    "find": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Search the ledger and capture an immutable selection.",
    },
    "enrich": {
        "supported": False,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Run bounded providers to attach versioned evidence.",
    },
    "organize": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Compile an exact organization proposal from a selection.",
    },
    "review": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Read and decide unresolved case review items.",
    },
    "apply": {
        "supported": True,
        "mutates_filesystem": True,
        "writes_ledger": True,
        "description": "Execute a preflighted proposal under a persisted capability.",
    },
    "resume": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": True,
        "description": "Reload bounded resume state for one case handle.",
    },
    "verify": {
        "supported": True,
        "mutates_filesystem": False,
        "writes_ledger": False,
        "description": "Check applied effects against the ledger and filesystem.",
    },
    "undo": {
        "supported": True,
        "mutates_filesystem": True,
        "writes_ledger": True,
        "description": "Undo an unchanged completed transaction.",
    },
}

INTENTS = ("organize", "enrich", "cluster", "search")

INTENT_OPERATIONS: dict[str, tuple[str, ...]] = {
    "organize": ("inspect", "find", "organize", "review", "apply", "verify", "undo"),
    "enrich": ("inspect", "find", "enrich", "review", "verify"),
    "cluster": ("inspect", "find", "enrich", "review", "verify"),
    "search": ("inspect", "find"),
}

# Legal next operations per derived state.  The ambient commands (context,
# capabilities, explain) are never next actions.  With an intent, the state
# list is intersected with the intent list; when the intersection is empty
# the prerequisite state list is kept.
STATE_NEXT_OPERATIONS: dict[str, tuple[str, ...]] = {
    "new": ("inspect",),
    "inspected": ("find", "enrich", "organize"),
    "selection_ready": ("enrich", "organize"),
    "plan_compiled": ("review", "apply"),
    "ready_for_review": ("review", "apply"),
    "applied": ("verify", "undo"),
    "undone": ("resume",),
    "completed": (),
    "abandoned": (),
    "open": ("inspect",),
}


def _validate_max_bytes(max_bytes: int) -> None:
    if not MIN_ENVELOPE_BYTES <= int(max_bytes) <= MAX_ENVELOPE_BYTES:
        raise PFIError(
            "PFI_INVALID_ARGUMENT",
            message=(
                f"max_bytes must be between {MIN_ENVELOPE_BYTES} and "
                f"{MAX_ENVELOPE_BYTES}"
            ),
        )


def _validate_intent(intent: str | None) -> None:
    if intent is not None and intent not in INTENTS:
        raise PFIError(
            "PFI_UNSUPPORTED_INTENT", message=f"unknown intent: {intent}"
        )


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def capabilities(
    ledger: Ledger, *, intent: str | None = None,
    max_bytes: int = DEFAULT_CONTEXT_MAX_BYTES,
) -> dict[str, Any]:
    """Return the versioned operation and intent capability envelope."""
    _validate_max_bytes(max_bytes)
    _validate_intent(intent)
    operations = [
        {
            "operation": name,
            "supported": bool(entry["supported"]),
            "mutates_filesystem": bool(entry["mutates_filesystem"]),
            "writes_ledger": bool(entry["writes_ledger"]),
            "description": entry["description"],
        }
        for name, entry in sorted(OPERATIONS.items())
    ]
    selected = (intent,) if intent is not None else INTENTS
    intents = [
        {
            "intent": name,
            "supported": all(OPERATIONS[op]["supported"] for op in INTENT_OPERATIONS[name]),
            "unsupported_operations": [
                op for op in INTENT_OPERATIONS[name]
                if not OPERATIONS[op]["supported"]
            ],
            "fallback": UNRESOLVED_FALLBACK,
        }
        for name in selected
    ]
    envelope = {
        "schema_version": AGENT_SCHEMA_VERSION,
        "summary_type": "agent-capabilities",
        "operations": operations,
        "intents": intents,
    }
    size = len(canonical_json(envelope).encode("utf-8"))
    if size + 1 > max_bytes:
        raise PFIError(
            "PFI_OUTPUT_TOO_LARGE",
            message=(
                f"capabilities envelope is {size} bytes, above max_bytes "
                f"{max_bytes}"
            ),
        )
    return envelope


def explain(code: str) -> dict[str, Any]:
    """Explain one stable error code from the registry."""
    entry = ERROR_CODES.get(str(code))
    if entry is None:
        raise PFIError(
            "PFI_INVALID_ARGUMENT", message=f"unknown error code: {code}"
        )
    return {
        "schema_version": AGENT_SCHEMA_VERSION,
        "summary_type": "agent-explain",
        "code": str(code),
        "summary": entry["summary"],
        "detail": entry["detail"],
        "recovery": entry["recovery"],
    }


def error_envelope(error: PFIError, *, command: str | None = None) -> dict[str, Any]:
    """Canonical stderr payload for one agent-contract failure."""
    return {
        "ok": False,
        "error_code": error.code,
        "error": error.message,
        "recovery": error.recovery,
        "command": command,
    }


def _cursor_offset(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        return int(_decode_cursor(cursor))
    except ValueError as exc:
        raise PFIError(
            "PFI_CURSOR_INVALID", message="cursor is not a valid continuation token"
        ) from exc


def _derive_state(
    ledger: Ledger, case: dict[str, Any], case_id: str,
    admitted_root_ids: list[str],
) -> str:
    """Derive the case state from durable rows only (see module table)."""
    if case["status"] == "abandoned":
        return "abandoned"
    if case["status"] == "completed":
        return "completed"
    transaction_states = [
        str(row["state"])
        for row in ledger.connection.execute(
            """
            SELECT t.state AS state FROM case_links l
            JOIN transactions t ON t.transaction_id=l.target_id
            WHERE l.case_id=? AND l.link_type='transaction'
            """,
            (case_id,),
        ).fetchall()
    ]
    if any(state != "undone" for state in transaction_states):
        return "applied"
    if transaction_states:
        return "undone"
    link_types = {
        str(row["link_type"])
        for row in ledger.connection.execute(
            "SELECT DISTINCT link_type FROM case_links WHERE case_id=?", (case_id,)
        ).fetchall()
    }
    if "proposal" in link_types:
        return "plan_compiled"
    if "selection" in link_types:
        return "selection_ready"
    if "pipeline-run" in link_types:
        return "inspected"
    if admitted_root_ids:
        placeholders = ",".join("?" * len(admitted_root_ids))
        scanned = ledger.connection.execute(
            f"""
            SELECT 1 FROM scans
            WHERE root_id IN ({placeholders})
              AND state IN ('complete', 'partial') LIMIT 1
            """,
            admitted_root_ids,
        ).fetchone()
        if scanned is not None:
            return "inspected"
    return "new"


def _case_summary(ledger: Ledger, case_id: str) -> dict[str, int]:
    totals = ledger.connection.execute(
        """
        SELECT COUNT(*) AS files_considered,
               COALESCE(SUM(f.byte_size), 0) AS bytes_considered,
               COALESCE(SUM(
                   CASE WHEN f.content_sha256 LIKE 'probe:%' THEN 1 ELSE 0 END
               ), 0) AS probe_hashed_files
        FROM files f JOIN case_roots cr ON cr.root_id=f.root_id
        WHERE cr.case_id=? AND f.status='active'
        """,
        (case_id,),
    ).fetchone()
    duplicates = ledger.connection.execute(
        """
        SELECT COUNT(*) AS exact_duplicate_groups,
               COALESCE(SUM(item_count), 0) AS duplicate_items
        FROM (
          SELECT COUNT(*) AS item_count FROM files f
          JOIN case_roots cr ON cr.root_id=f.root_id
          WHERE cr.case_id=? AND f.status='active'
            AND f.content_sha256 IS NOT NULL
            AND f.content_sha256 NOT LIKE 'probe:%'
          GROUP BY f.content_sha256 HAVING COUNT(*) > 1
        )
        """,
        (case_id,),
    ).fetchone()
    counts = review_counts(ledger, case_id)
    unresolved = sum(
        value for status, value in counts.items() if status not in TERMINAL_DISPOSITIONS
    )
    return {
        "files_considered": int(totals["files_considered"]),
        "bytes_considered": int(totals["bytes_considered"]),
        "exact_duplicate_groups": int(duplicates["exact_duplicate_groups"]),
        "duplicate_items": int(duplicates["duplicate_items"]),
        "unresolved_reviews": int(unresolved),
        "probe_hashed_files": int(totals["probe_hashed_files"]),
    }


def _case_warnings(
    ledger: Ledger, case: dict[str, Any], case_id: str,
    admitted_rows: list[dict[str, Any]],
) -> list[str]:
    warnings: list[str] = []
    if case["status"] in ("completed", "abandoned"):
        warnings.append(
            f"case is {case['status']}; it no longer accepts new work or links"
        )
    proposed = ledger.connection.execute(
        "SELECT COUNT(*) AS count FROM case_roots WHERE case_id=? AND root_id IS NULL",
        (case_id,),
    ).fetchone()["count"]
    if proposed:
        warnings.append(f"{proposed} proposed case root(s) are not admitted yet")
    for row in admitted_rows[:3]:
        running = ledger.connection.execute(
            "SELECT 1 FROM scans WHERE root_id=? AND state='running' LIMIT 1",
            (row["root_id"],),
        ).fetchone()
        finished = ledger.connection.execute(
            "SELECT 1 FROM scans WHERE root_id=? "
            "AND state IN ('complete', 'partial') LIMIT 1",
            (row["root_id"],),
        ).fetchone()
        if running is not None:
            warnings.append(
                _clip(f"a scan of admitted root {row['path']} is currently running", 500)
            )
        elif finished is None:
            warnings.append(
                _clip(f"admitted root {row['path']} has no finished scan yet", 500)
            )
    return warnings[:WARNING_LIMIT]


def _next_actions(case_id: str, state: str, intent: str | None) -> list[dict[str, Any]]:
    candidates = list(STATE_NEXT_OPERATIONS.get(state, ()))
    if intent is not None:
        focused = [op for op in candidates if op in INTENT_OPERATIONS[intent]]
        candidates = focused or candidates
    actions: list[dict[str, Any]] = []
    # Mode flags that make a next_action command executable exactly as printed.
    command_suffix = {"find": " --duplicates"}
    for name in candidates:
        entry = OPERATIONS[name]
        if not entry["supported"]:
            continue
        actions.append({
            "id": name,
            "command": f"pfi {name} --case {case_id}{command_suffix.get(name, '')}",
            "mutates_filesystem": bool(entry["mutates_filesystem"]),
            "writes_ledger": bool(entry["writes_ledger"]),
            "description": entry["description"],
        })
    if not actions:
        actions = [{
            "id": "wait",
            "command": None,
            "mutates_filesystem": False,
            "writes_ledger": False,
            "description": "no supported operations for this state yet",
        }]
    return actions


def _settle_byte_count(payload: dict[str, Any]) -> int:
    """Fix byte_count to its own serialized length and return that length."""
    for _ in range(4):
        encoded = len(canonical_json(payload).encode("utf-8"))
        if payload["byte_count"] == encoded:
            return encoded
        payload["byte_count"] = encoded
    return len(canonical_json(payload).encode("utf-8"))


def case_context(
    ledger: Ledger, case_id: str, *, intent: str | None = None,
    max_bytes: int = DEFAULT_CONTEXT_MAX_BYTES, cursor: str | None = None,
) -> dict[str, Any]:
    """Return the bounded agent context envelope for one case.

    The envelope is derived entirely from durable state, keeps only bounded
    detail samples, and never includes per-file manifests.  ``continuation``
    is a stable cursor over unresolved review items; ``byte_count`` is the
    serialized JSON length without the single trailing newline.
    """
    _validate_max_bytes(max_bytes)
    _validate_intent(intent)
    try:
        case = _case_row(ledger, case_id)
    except ValueError as exc:
        raise PFIError(
            "PFI_CASE_NOT_FOUND", message="no case exists with the given case_id"
        ) from exc
    after = _cursor_offset(cursor)

    admitted_rows = [
        dict(row)
        for row in ledger.connection.execute(
            "SELECT root_id, path FROM case_roots "
            "WHERE case_id=? AND root_id IS NOT NULL ORDER BY path",
            (case_id,),
        ).fetchall()
    ]
    state = _derive_state(ledger, case, case_id, [row["root_id"] for row in admitted_rows])

    inbox = review_inbox(
        ledger, case_id, cursor=cursor, limit=DECISION_SAMPLE_LIMIT,
        max_bytes=max_bytes,
    )
    page_items = inbox["items"]
    decisions = [
        {
            "review_item_id": item["review_item_id"],
            "review_kind": item["review_kind"],
            "priority": item["priority"],
            "reason": _clip(str(item["reason"]), 4000),
            "requested_action": item["requested_action"],
        }
        for item in page_items
    ]
    decision_keys = [str(item["cursor_key"]) for item in page_items]
    more = bool(inbox["truncated"])

    envelope: dict[str, Any] = {
        "schema_version": AGENT_SCHEMA_VERSION,
        "summary_type": "agent-context",
        "case_id": case_id,
        "intent": intent,
        "state": state,
        "objective": _clip(str(case["objective"]), 2000),
        "summary": _case_summary(ledger, case_id),
        "decisions_needed": decisions,
        "warnings": _case_warnings(ledger, case, case_id, admitted_rows),
        "next_actions": _next_actions(case_id, state, intent),
        "continuation": None,
        "byte_count": 0,
    }
    while True:
        kept = len(envelope["decisions_needed"])
        if kept < len(page_items) or more:
            envelope["continuation"] = (
                _encode_cursor(decision_keys[kept - 1])
                if kept else _encode_cursor(str(after))
            )
        else:
            envelope["continuation"] = None
        size = _settle_byte_count(envelope)
        if size + 1 <= max_bytes:
            return envelope
        if envelope["decisions_needed"]:
            envelope["decisions_needed"].pop()
            continue
        if envelope["warnings"]:
            envelope["warnings"].pop()
            continue
        raise PFIError(
            "PFI_OUTPUT_TOO_LARGE",
            message=(
                f"minimal agent context envelope is {size} bytes, above "
                f"max_bytes {max_bytes}"
            ),
        )
