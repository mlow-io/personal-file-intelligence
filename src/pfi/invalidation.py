"""Selective, read-only derived-view invalidation and explicit refreshes.

The ledger already retains the immutable inputs needed to decide whether a
derived view is current.  This module intentionally persists no second
invalidation graph: a report compares one changed source/evidence handle with
selection snapshots and pinned cluster inputs at read time.  Refreshing is a
separate, one-target operation that creates the ordinary next immutable
selection, cluster run, rule run, or proposal.
"""

from __future__ import annotations

import json
from typing import Any

from .clusters import run_cluster
from .db import Ledger
from .plans import create_proposal
from .specs import file_matches_query_spec, run_query_spec, shadow_rule
from .util import stable_hash


_MAX_SOURCES = 100
_MAX_ITEMS = 500


def _identity(row: Any) -> dict[str, Any]:
    return {
        "status": row["status"], "relative_path": row["relative_path"],
        "device": row["device"], "inode": row["inode"],
        "byte_size": row["byte_size"], "mtime_ns": row["mtime_ns"],
        "content_sha256": row["content_sha256"],
    }


def _snapshot_changed(ledger: Ledger, selection_id: str, file_id: str) -> bool:
    row = ledger.connection.execute(
        """SELECT si.*, f.status, f.relative_path AS current_path, f.device AS current_device,
                  f.inode AS current_inode, f.byte_size AS current_size,
                  f.mtime_ns AS current_mtime, f.content_sha256
           FROM selection_items si JOIN files f ON f.file_id=si.file_id
           WHERE si.selection_id=? AND si.file_id=?""",
        (selection_id, file_id),
    ).fetchone()
    if row is None:
        return False
    return (
        row["status"] != "active" or row["relative_path"] != row["current_path"]
        or row["device"] != row["current_device"] or row["inode"] != row["current_inode"]
        or row["byte_size"] != row["current_size"] or row["mtime_ns"] != row["current_mtime"]
    )


def _in_selection_snapshot(ledger: Ledger, selection_id: str, file_id: str) -> bool:
    return ledger.connection.execute(
        "SELECT 1 FROM selection_items WHERE selection_id=? AND file_id=?",
        (selection_id, file_id),
    ).fetchone() is not None


def _selection_has_identity_drift(ledger: Ledger, selection_id: str) -> bool:
    rows = ledger.connection.execute(
        "SELECT file_id FROM selection_items WHERE selection_id=?", (selection_id,)
    ).fetchall()
    return any(_snapshot_changed(ledger, selection_id, row["file_id"]) for row in rows)


def _refreshed_selection_descendant(ledger: Ledger, selection: Any) -> Any | None:
    """Return the sole newest descendant in this selection's explicit refresh chain.

    QuerySpec hashes identify a query definition, not an execution lineage.  In
    particular, two callers can independently create snapshots from the same
    definition.  A derived view may therefore advance only through the
    persisted parent/child refresh links that start at its own selection.
    """
    current = selection
    while True:
        children = ledger.connection.execute(
            """
            SELECT s.* FROM selections s
            WHERE s.refreshed_from_selection_id=?
               OR s.selection_id IN (
                   SELECT new_selection_id FROM selection_refreshes
                   WHERE previous_selection_id=?
               )
            ORDER BY s.created_at, s.selection_id
            """,
            (current["selection_id"], current["selection_id"]),
        ).fetchall()
        if not children:
            return None if current["selection_id"] == selection["selection_id"] else current
        if len(children) != 1:
            raise ValueError("selection refresh lineage is ambiguous; refresh the target selection explicitly")
        child = children[0]
        if child["query_spec_hash"] != selection["query_spec_hash"]:
            raise ValueError("selection refresh lineage changed QuerySpec; refresh the target selection explicitly")
        current = child


def _predicates(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [*spec.get("include", []), *spec.get("exclude", [])]


def _query_depends_on_artifact(spec: dict[str, Any], artifact: Any) -> bool:
    """Return true only for a declared query dependency on this evidence."""
    for predicate in _predicates(spec):
        if predicate.get("op") != "evidence" or predicate.get("kind") != artifact["kind"]:
            continue
        if predicate.get("provider") and predicate["provider"] != artifact["provider"]:
            continue
        return True
    # Text extraction changes the FTS materialized by lexical predicates.
    return artifact["kind"] == "text.extract" and any(
        predicate.get("op") == "lexical" for predicate in _predicates(spec)
    )


def _source_rows(
    ledger: Ledger, *, file_ids: list[str], artifact_ids: list[str],
) -> tuple[list[Any], list[Any]]:
    if not file_ids and not artifact_ids:
        raise ValueError("impact report requires at least one --file or --artifact handle")
    if len(file_ids) + len(artifact_ids) > _MAX_SOURCES:
        raise ValueError(f"impact report accepts at most {_MAX_SOURCES} source handles")
    files: dict[str, Any] = {}
    artifacts: list[Any] = []
    for file_id in dict.fromkeys(file_ids):
        row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (file_id,)).fetchone()
        if row is None:
            raise ValueError(f"unknown file_id: {file_id}")
        files[file_id] = row
    for artifact_id in dict.fromkeys(artifact_ids):
        row = ledger.connection.execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
        if row is None:
            raise ValueError(f"unknown artifact_id: {artifact_id}")
        artifacts.append(row)
        files[row["file_id"]] = ledger.connection.execute(
            "SELECT * FROM files WHERE file_id=?", (row["file_id"],)
        ).fetchone()
    return list(files.values()), artifacts


def _evidence_refresh(artifact: Any, source: Any) -> dict[str, Any]:
    """Describe evidence currency without scheduling or invoking a provider."""
    current_input = source["content_sha256"] or stable_hash({
        "size": source["byte_size"], "mtime_ns": source["mtime_ns"],
    })
    current = source["status"] == "active" and artifact["input_hash"] == current_input
    return {
        "artifact_id": artifact["artifact_id"], "file_id": artifact["file_id"],
        "kind": artifact["kind"],
        "state": "current-evidence" if current else "stale-evidence",
        "note": (
            "current evidence for this file; downstream derived views may need refresh"
            if current else
            "evidence input no longer matches this file; refresh it through the existing bounded evidence workflow before refreshing dependent views"
        ),
    }


def impact_report(
    ledger: Ledger, *, file_ids: list[str] | None = None,
    artifact_ids: list[str] | None = None, limit: int = 100,
) -> dict[str, Any]:
    """Explain current/stale views affected by exact source/evidence handles.

    It is deliberately read-only.  A source identity is checked against the
    immutable selection snapshot; an artifact affects only QuerySpecs that
    explicitly consume its kind/provider and cluster runs that pinned a
    replaceable matching vector binding.
    """
    source_files, source_artifacts = _source_rows(
        ledger, file_ids=list(file_ids or []), artifact_ids=list(artifact_ids or [])
    )
    limit = max(1, min(int(limit), _MAX_ITEMS))
    source_file_ids = {row["file_id"] for row in source_files}
    source_by_id = {row["file_id"]: row for row in source_files}
    selection_reasons: dict[str, list[str]] = {}
    selection_rows = ledger.connection.execute("SELECT * FROM selections ORDER BY created_at, selection_id").fetchall()
    for selection in selection_rows:
        reasons: list[str] = []
        query = json.loads(selection["query_json"])
        for file_id in source_file_ids:
            if _snapshot_changed(ledger, selection["selection_id"], file_id):
                reasons.append(f"source identity for {file_id} no longer matches this immutable selection snapshot")
            elif (
                selection["query_spec_hash"] is not None
                and not _in_selection_snapshot(ledger, selection["selection_id"], file_id)
                and file_matches_query_spec(ledger, source_by_id[file_id], query)
            ):
                # The changed file was never a member, but its current row now
                # falls inside this reproducible QuerySpec: the immutable
                # snapshot silently under-covers it.
                reasons.append(
                    f"source file {file_id} now satisfies this QuerySpec but is absent from the immutable snapshot"
                )
        for artifact in source_artifacts:
            source = source_by_id[artifact["file_id"]]
            if (
                artifact["created_at"] > selection["created_at"]
                and (selection["root_id"] is None or selection["root_id"] == source["root_id"])
                and _query_depends_on_artifact(query, artifact)
            ):
                reasons.append(
                    f"new {artifact['kind']} evidence {artifact['artifact_id']} is a declared QuerySpec dependency"
                )
        direct = ledger.connection.execute(
            "SELECT 1 FROM selection_items WHERE selection_id=? AND file_id IN (%s) LIMIT 1"
            % ",".join("?" for _ in source_file_ids),
            (selection["selection_id"], *source_file_ids),
        ).fetchone() if source_file_ids else None
        if direct or reasons:
            selection_reasons[selection["selection_id"]] = list(dict.fromkeys(reasons))

    items: list[dict[str, Any]] = []
    for selection_id, reasons in selection_reasons.items():
        selection = next(row for row in selection_rows if row["selection_id"] == selection_id)
        query = json.loads(selection["query_json"])
        can_refresh = selection["query_spec_hash"] is not None and "schema_version" in query
        items.append({
            "subject": {"kind": "selection", "handle": selection_id},
            "state": "stale" if reasons else "current",
            "reason": "; ".join(reasons) if reasons else "immutable snapshot remains current; changed evidence is not a declared query input",
            "recompute": "refresh-selection" if reasons and can_refresh else "none",
        })

    cluster_reasons: dict[str, list[str]] = {}
    cluster_rows = ledger.connection.execute("SELECT * FROM cluster_runs ORDER BY created_at, cluster_run_id").fetchall()
    for cluster in cluster_rows:
        reasons = list(selection_reasons.get(cluster["selection_id"], []))
        bindings = json.loads(cluster["signal_bindings_json"])
        for artifact in source_artifacts:
            for binding in bindings.get("signals", []):
                if binding.get("kind") != "vector" or binding.get("vector_kind") != artifact["kind"]:
                    continue
                prior = next((entry for entry in binding.get("artifact_inputs", []) if entry.get("file_id") == artifact["file_id"]), None)
                if prior and prior.get("artifact_id") != artifact["artifact_id"] and artifact["created_at"] > cluster["created_at"]:
                    reasons.append(
                        f"new pinned {artifact['kind']} artifact replaces vector input {prior['artifact_id']}"
                    )
        if cluster["base_cluster_run_id"] and cluster["base_cluster_run_id"] in cluster_reasons:
            reasons.append(f"base cluster run {cluster['base_cluster_run_id']} is stale")
        if cluster["selection_id"] in selection_reasons or reasons:
            cluster_reasons[cluster["cluster_run_id"]] = list(dict.fromkeys(reasons))
    for cluster_id, reasons in cluster_reasons.items():
        items.append({
            "subject": {"kind": "cluster-run", "handle": cluster_id},
            "state": "stale" if reasons else "current",
            "reason": "; ".join(reasons) if reasons else "pinned selection and signal bindings remain current",
            "recompute": "rerun-cluster" if reasons else "none",
        })

    rule_reasons: dict[str, list[str]] = {}
    rule_rows = ledger.connection.execute("SELECT * FROM saved_rules ORDER BY name, version").fetchall()
    for rule in rule_rows:
        reasons: list[str] = []
        last = ledger.connection.execute(
            "SELECT * FROM rule_runs WHERE rule_id=? ORDER BY created_at DESC, run_id DESC LIMIT 1", (rule["rule_id"],)
        ).fetchone()
        if last and last["selection_id"] in selection_reasons:
            reasons.extend(selection_reasons[last["selection_id"]])
        query = json.loads(rule["query_spec_json"])
        for artifact in source_artifacts:
            source = source_by_id[artifact["file_id"]]
            if last and artifact["created_at"] > last["created_at"] and _query_depends_on_artifact(query, artifact):
                # A rule's root is resolved through its last concrete selection;
                # do not invalidate an unrelated root merely because kinds match.
                selection = ledger.connection.execute("SELECT root_id FROM selections WHERE selection_id=?", (last["selection_id"],)).fetchone()
                if selection and (selection["root_id"] is None or selection["root_id"] == source["root_id"]):
                    reasons.append(f"new {artifact['kind']} evidence is a declared saved-rule query dependency")
        if last and last["selection_id"] not in selection_reasons:
            for file_id in source_file_ids:
                if not _in_selection_snapshot(ledger, last["selection_id"], file_id) and file_matches_query_spec(
                    ledger, source_by_id[file_id], query
                ):
                    reasons.append(
                        f"source file {file_id} now satisfies this rule's QuerySpec but is absent from the last shadow run snapshot"
                    )
        if last and (last["selection_id"] in selection_reasons or reasons):
            rule_reasons[rule["rule_id"]] = list(dict.fromkeys(reasons))
    for rule_id, reasons in rule_reasons.items():
        items.append({
            "subject": {"kind": "rule", "handle": rule_id},
            "state": "stale" if reasons else "current",
            "reason": "; ".join(reasons) if reasons else "last shadow run remains current for the changed source",
            "recompute": "rerun-workflow" if reasons else "none",
        })

    proposal_rows = ledger.connection.execute("SELECT * FROM proposals ORDER BY created_at, proposal_id").fetchall()
    for proposal in proposal_rows:
        reasons = selection_reasons.get(proposal["selection_id"], [])
        if proposal["selection_id"] in selection_reasons:
            items.append({
                "subject": {"kind": "proposal", "handle": proposal["proposal_id"]},
                "state": "stale" if reasons else "current",
                "reason": "; ".join(reasons) if reasons else "proposal snapshot remains current for the changed source",
                "recompute": "rebuild-proposal" if reasons else "none",
            })

    current_count = sum(item["state"] == "current" for item in items)
    stale_count = sum(item["state"] == "stale" for item in items)
    return {
        "schema_version": 1, "summary_type": "selective-invalidation",
        "read_only": True, "source_files": [
            {"file_id": row["file_id"], "identity": _identity(row)} for row in source_files
        ],
        "source_artifacts": [
            {"artifact_id": row["artifact_id"], "file_id": row["file_id"], "kind": row["kind"], "created_at": row["created_at"]}
            for row in source_artifacts
        ],
        "evidence_refreshes": [_evidence_refresh(row, source_by_id[row["file_id"]]) for row in source_artifacts],
        "current_count": current_count, "stale_count": stale_count,
        "truncated": len(items) > limit, "items": items[:limit],
        "note": "reporting is read-only; recompute one stale target explicitly and prior immutable records remain retained",
    }


def recompute_impact(ledger: Ledger, *, kind: str, handle: str) -> dict[str, Any]:
    """Create exactly one next immutable view; never auto-walk dependents."""
    if kind == "selection":
        row = ledger.connection.execute("SELECT * FROM selections WHERE selection_id=?", (handle,)).fetchone()
        if row is None:
            raise ValueError(f"unknown selection_id: {handle}")
        if row["query_spec_hash"] is None:
            raise ValueError("selection has no reproducible QuerySpec; create an explicit new selection")
        result = run_query_spec(ledger, json.loads(row["query_json"]))
        return {"kind": kind, "handle": handle, "result": result, "note": "only this selection was refreshed"}
    if kind == "cluster-run":
        row = ledger.connection.execute("SELECT * FROM cluster_runs WHERE cluster_run_id=?", (handle,)).fetchone()
        if row is None:
            raise ValueError(f"unknown cluster_run_id: {handle}")
        selection = ledger.connection.execute("SELECT * FROM selections WHERE selection_id=?", (row["selection_id"],)).fetchone()
        latest = _refreshed_selection_descendant(ledger, selection) if selection["query_spec_hash"] else None
        if latest is None and _selection_has_identity_drift(ledger, selection["selection_id"]):
            raise ValueError("refresh the stale selection explicitly before rerunning this cluster")
        spec = json.loads(row["spec_json"])
        spec["selection_id"] = latest["selection_id"] if latest else selection["selection_id"]
        return {"kind": kind, "handle": handle, "result": run_cluster(ledger, spec), "note": "only this cluster was rerun"}
    if kind == "rule":
        row = ledger.connection.execute("SELECT * FROM saved_rules WHERE rule_id=?", (handle,)).fetchone()
        if row is None:
            raise ValueError(f"unknown rule_id: {handle}")
        return {"kind": kind, "handle": handle,
                "result": shadow_rule(ledger, f"{row['name']}@{row['version']}"), "note": "only this rule was shadow-rerun"}
    if kind == "proposal":
        proposal = ledger.connection.execute("SELECT * FROM proposals WHERE proposal_id=?", (handle,)).fetchone()
        if proposal is None:
            raise ValueError(f"unknown proposal_id: {handle}")
        selection = ledger.connection.execute("SELECT * FROM selections WHERE selection_id=?", (proposal["selection_id"],)).fetchone()
        latest = _refreshed_selection_descendant(ledger, selection) if selection["query_spec_hash"] else None
        if latest is None:
            raise ValueError("refresh the proposal selection explicitly before rebuilding this proposal")
        plan = json.loads(proposal["plan_json"])
        old_ids = {row["file_id"] for row in ledger.connection.execute("SELECT file_id FROM selection_items WHERE selection_id=?", (selection["selection_id"],))}
        new_ids = {row["file_id"] for row in ledger.connection.execute("SELECT file_id FROM selection_items WHERE selection_id=?", (latest["selection_id"],))}
        if old_ids != new_ids:
            raise ValueError("refreshed selection membership changed; compile an explicit new proposal")
        operations = [
            {key: value for key, value in operation.items() if key in {"file_id", "action", "destination_relative_path", "reason"}}
            for operation in plan["operations"]
        ]
        result = create_proposal(ledger, {"selection_id": latest["selection_id"], "summary": proposal["summary"], "operations": operations})
        return {"kind": kind, "handle": handle, "result": result, "note": "only this proposal was rebuilt"}
    raise ValueError("kind must be selection, cluster-run, rule, or proposal")
