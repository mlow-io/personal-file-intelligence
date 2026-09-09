"""M9 selective invalidation stays narrow, read-only, and history-preserving."""

from __future__ import annotations

from array import array
import os
import json
import subprocess
import sys
import uuid
from pathlib import Path

from pfi.clusters import run_cluster
from pfi.evaluation import register_model_release
from pfi.evidence import put_artifact
from pfi.invalidation import impact_report, recompute_impact
from pfi.jobs import register_provider
from pfi.plans import create_proposal
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.specs import run_query_spec, save_rule, shadow_rule
from pfi.util import utc_now


REPOSITORY = Path(__file__).resolve().parents[1]


def _limits() -> dict[str, int]:
    return {"max_items": 20, "max_vector_bytes": 4096, "max_neighbors": 4,
            "max_comparisons": 100, "max_runtime_seconds": 10,
            "max_candidate_configurations": 3}


def _source_fixture(tmp_path: Path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    from pfi.db import Ledger
    ledger = Ledger(tmp_path / "state" / "ledger.sqlite3")
    scan = scan_root(ledger, root, hash_all=True)
    spec = {"schema_version": 1, "root": str(root), "include": [{"op": "extension_in", "values": [".txt"]}]}
    selection = run_query_spec(ledger, spec)["selection"]
    cluster = run_cluster(ledger, {"schema_version": 1, "selection_id": selection["selection_id"],
                                   "algorithm": "exact_components", "signals": [{"kind": "exact-content"}],
                                   "limits": _limits()})
    rule = save_rule(ledger, {"name": "text-fixture", "version": "1", "query_spec": spec,
                              "organization_spec": {"schema_version": 1, "rules": [
                                  {"when": [], "action": "move", "destination_folder": "Reviewed"}
                              ]}})
    shadow_rule(ledger, "text-fixture@1")
    rows = ledger.connection.execute(
        "SELECT file_id, relative_path FROM files WHERE root_id=? ORDER BY relative_path", (scan["root_id"],)
    ).fetchall()
    proposal = create_proposal(ledger, {"selection_id": selection["selection_id"], "summary": "fixture proposal",
                                        "operations": [{"file_id": row["file_id"], "action": "copy",
                                                        "destination_relative_path": "Reviewed/" + row["relative_path"]}
                                                       for row in rows]})
    return ledger, root, rows, selection, cluster, rule, proposal


def _states(report: dict) -> dict[tuple[str, str], dict]:
    return {(item["subject"]["kind"], item["subject"]["handle"]): item for item in report["items"]}


def test_source_identity_invalidation_is_read_only_and_recomputes_one_handle_at_a_time(tmp_path: Path) -> None:
    ledger, root, rows, selection, cluster, rule, proposal = _source_fixture(tmp_path)
    try:
        changed = root / "one.txt"
        changed.write_text("one changed", encoding="utf-8")
        os.utime(changed, ns=(changed.stat().st_atime_ns, changed.stat().st_mtime_ns + 1_000_000))
        scan_root(ledger, root, hash_all=True)
        before = {
            table: ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("selections", "cluster_runs", "rule_runs", "proposals")
        }
        report = impact_report(ledger, file_ids=[rows[0]["file_id"]])
        states = _states(report)
        for kind, handle in (("selection", selection["selection_id"]), ("cluster-run", cluster["cluster_run_id"]),
                             ("rule", rule["rule_id"]), ("proposal", proposal["proposal_id"])):
            assert states[(kind, handle)]["state"] == "stale"
        assert states[("selection", selection["selection_id"])]["recompute"] == "refresh-selection"
        assert report["read_only"] is True
        after_report = {
            table: ledger.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in before
        }
        assert after_report == before

        refreshed = recompute_impact(ledger, kind="selection", handle=selection["selection_id"])["result"]
        assert refreshed["selection"]["selection_id"] != selection["selection_id"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM cluster_runs").fetchone()[0] == before["cluster_runs"]

        rerun = recompute_impact(ledger, kind="cluster-run", handle=cluster["cluster_run_id"])["result"]
        assert rerun["cluster_run_id"] != cluster["cluster_run_id"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM rule_runs").fetchone()[0] == before["rule_runs"]

        rerule = recompute_impact(ledger, kind="rule", handle=rule["rule_id"])["result"]
        assert rerule["run_id"]
        rebuilt = recompute_impact(ledger, kind="proposal", handle=proposal["proposal_id"])["result"]
        assert rebuilt["proposal_id"] != proposal["proposal_id"]
        assert ledger.connection.execute("SELECT COUNT(*) FROM selections").fetchone()[0] == before["selections"] + 1
        assert ledger.connection.execute("SELECT COUNT(*) FROM proposals").fetchone()[0] == before["proposals"] + 1
    finally:
        ledger.close()


def test_new_evidence_only_invalidates_declared_query_and_pinned_vector_dependencies(tmp_path: Path) -> None:
    ledger, root, rows, _selection, _cluster, _rule, _proposal = _source_fixture(tmp_path)
    try:
        provider_config = {"command": [sys.executable, "-c", "raise SystemExit(0)"], "fixture": "invalidation"}
        provider = register_provider(ledger, {"schema_version": 1, "provider_id": "invalidation-fixture",
                                               "adapter": "command-json", "capabilities": [{"kind": "embedding.text"}],
                                               "config": provider_config})
        release = register_model_release(ledger, {"provider_id": "invalidation-fixture", "name": "invalidation-fixture",
                                                    "version": "1", "model_id": "invalidation-fixture", "revision": "1",
                                                    "config": {"dimensions": 2, "normalization": "l2"}})

        def put_vector(file_id: str, result_hash: str) -> str:
            artifact_id = put_artifact(ledger, file_id=file_id, kind="embedding.text", provider="invalidation-fixture",
                                       provider_release_id=provider["provider_release_id"], model="invalidation-fixture", version="1",
                                       payload={"dimensions": 2, "dtype": "float32", "normalization": "l2"},
                                       config=provider_config, content_scope=True, result_hash=result_hash)
            ledger.connection.execute(
                """INSERT INTO vector_artifacts(vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at)
                   VALUES(?, ?, 2, 'float32', 'l2', ?, ?)""",
                (str(uuid.uuid4()), artifact_id, array("f", [1.0, 0.0]).tobytes(), utc_now()),
            )
            ledger.connection.commit()
            return artifact_id

        first = put_vector(rows[0]["file_id"], "first")
        put_vector(rows[1]["file_id"], "second")
        query = {"schema_version": 1, "root": str(root), "include": [{"op": "evidence", "kind": "embedding.text"}]}
        selected = run_query_spec(ledger, query)["selection"]
        cluster = run_cluster(ledger, {"schema_version": 1, "selection_id": selected["selection_id"],
                                       "algorithm": "vector_communities", "signals": [{"kind": "vector", "release_id": release["release_id"],
                                                                                              "vector_kind": "embedding.text"}],
                                       "parameters": {"cosine_threshold": 0.9}, "limits": _limits()})
        unrelated = create_selection(ledger, file_ids=[rows[0]["file_id"]], query={"reason": "explicit"})
        replacement = put_vector(rows[0]["file_id"], "replacement")
        report = impact_report(ledger, artifact_ids=[replacement])
        states = _states(report)
        assert report["evidence_refreshes"] == [{
            "artifact_id": replacement, "file_id": rows[0]["file_id"], "kind": "embedding.text",
            "state": "current-evidence",
            "note": "current evidence for this file; downstream derived views may need refresh",
        }]
        assert states[("selection", selected["selection_id"])]["state"] == "stale"
        assert states[("cluster-run", cluster["cluster_run_id"])]["state"] == "stale"
        assert states[("selection", unrelated["selection_id"])]["state"] == "current"
        assert states[("selection", unrelated["selection_id"])]["recompute"] == "none"
        assert first != replacement
        changed = root / "one.txt"
        changed.write_text("new source bytes", encoding="utf-8")
        os.utime(changed, ns=(changed.stat().st_atime_ns, changed.stat().st_mtime_ns + 1_000_000))
        scan_root(ledger, root, hash_all=True)
        stale_evidence = impact_report(ledger, artifact_ids=[replacement])["evidence_refreshes"]
        assert stale_evidence[0]["state"] == "stale-evidence"
        assert "bounded evidence workflow" in stale_evidence[0]["note"]
    finally:
        ledger.close()


def test_recompute_follows_only_the_target_selection_refresh_lineage(tmp_path: Path) -> None:
    ledger, root, rows, selection, cluster, _rule, proposal = _source_fixture(tmp_path)
    try:
        changed = root / "one.txt"
        changed.write_text("one changed", encoding="utf-8")
        os.utime(changed, ns=(changed.stat().st_atime_ns, changed.stat().st_mtime_ns + 1_000_000))
        scan_root(ledger, root, hash_all=True)

        refreshed = recompute_impact(ledger, kind="selection", handle=selection["selection_id"])["result"]["selection"]
        selection_row = ledger.connection.execute(
            "SELECT query_json, query_spec_hash, root_id FROM selections WHERE selection_id=?",
            (selection["selection_id"],),
        ).fetchone()
        query = json.loads(selection_row["query_json"])
        independent = create_selection(ledger, file_ids=[row["file_id"] for row in rows], query=query,
                                       root_id=selection_row["root_id"])
        ledger.connection.execute(
            "UPDATE selections SET query_spec_hash=? WHERE selection_id=?",
            (selection_row["query_spec_hash"], independent["selection_id"]),
        )
        ledger.connection.commit()

        rerun = recompute_impact(ledger, kind="cluster-run", handle=cluster["cluster_run_id"])["result"]
        rebuilt = recompute_impact(ledger, kind="proposal", handle=proposal["proposal_id"])["result"]
        rerun_selection = ledger.connection.execute(
            "SELECT selection_id FROM cluster_runs WHERE cluster_run_id=?", (rerun["cluster_run_id"],)
        ).fetchone()["selection_id"]
        proposal_selection = ledger.connection.execute(
            "SELECT selection_id FROM proposals WHERE proposal_id=?", (rebuilt["proposal_id"],)
        ).fetchone()["selection_id"]
        assert refreshed["selection_id"] != independent["selection_id"]
        assert rerun_selection == refreshed["selection_id"]
        assert proposal_selection == refreshed["selection_id"]
    finally:
        ledger.close()


def test_cli_exposes_the_read_only_report_on_a_disposable_ledger(tmp_path: Path) -> None:
    ledger, root, rows, _selection, _cluster, _rule, _proposal = _source_fixture(tmp_path)
    try:
        changed = root / "one.txt"
        changed.write_text("changed through fixture", encoding="utf-8")
        os.utime(changed, ns=(changed.stat().st_atime_ns, changed.stat().st_mtime_ns + 1_000_000))
        scan_root(ledger, root, hash_all=True)
    finally:
        ledger.close()
    completed = subprocess.run(
        [str(REPOSITORY / "bin" / "pfi"), "--state-dir", str(tmp_path / "state"),
         "impact-report", "--file", rows[0]["file_id"]],
        cwd=REPOSITORY, check=True, text=True, capture_output=True,
    )
    payload = json.loads(completed.stdout)
    assert payload["read_only"] is True
    assert any(item["state"] == "stale" for item in payload["items"])
