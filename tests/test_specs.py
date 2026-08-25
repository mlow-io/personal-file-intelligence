from __future__ import annotations

from pathlib import Path

from pfi.db import Ledger
from pfi.evidence import put_artifact
from pfi.scanner import scan_root
from pfi.specs import compile_organization_spec, run_query_spec, save_rule, shadow_rule


def test_query_spec_is_deterministic_and_records_refresh_diff(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "invoice.txt").write_text("camera invoice", encoding="utf-8")
    (root / "notes.md").write_text("unrelated", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        spec = {
            "schema_version": 1,
            "root": str(root),
            "include": [{"op": "extension_in", "values": ["txt"]}],
            "exclude": [],
        }
        first = run_query_spec(ledger, spec)
        second = run_query_spec(ledger, spec)
        assert first["selection"]["selection_id"] == second["selection"]["selection_id"]
        assert first["query_spec_hash"] == second["query_spec_hash"]

        (root / "receipt.txt").write_text("new receipt", encoding="utf-8")
        scan_root(ledger, root, hash_all=True)
        refreshed = run_query_spec(ledger, spec)
        assert refreshed["selection"]["selection_id"] != first["selection"]["selection_id"]
        assert len(refreshed["refresh"]["added"]) == 1
        assert refreshed["refresh"]["removed"] == []


def test_organization_compiler_and_saved_rule_shadow_are_stable(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "receipt.txt").write_text("store receipt", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        row = ledger.connection.execute("SELECT * FROM files").fetchone()
        put_artifact(
            ledger, file_id=row["file_id"], kind="classification.document", provider="fixture",
            model="fixture", version="1", confidence=0.95, payload={"label": "receipt", "labels": ["finance"]},
        )
        ledger.connection.commit()
        query_spec = {
            "schema_version": 1, "root": str(root),
            "include": [{"op": "evidence", "kind": "classification.document", "payload_equals": {"label": "receipt"}}],
            "exclude": [],
        }
        query = run_query_spec(ledger, query_spec)
        organization = {
            "schema_version": 1, "selection_id": query["selection"]["selection_id"],
            "rules": [{"name": "receipts", "when": [], "destination_folder": "Finance/Receipts"}],
        }
        first = compile_organization_spec(ledger, organization, persist_proposal=False)
        second = compile_organization_spec(ledger, organization, persist_proposal=False)
        assert first["plan_hash"] == second["plan_hash"]
        assert first["operations"] == second["operations"]

        saved = save_rule(
            ledger,
            {"name": "finance", "version": "1", "query_spec": query_spec,
             "organization_spec": {"schema_version": 1, "rules": organization["rules"]}},
        )
        shadow1 = shadow_rule(ledger, "finance")
        shadow2 = shadow_rule(ledger, "finance@1")
        assert shadow1["rule_id"] == saved["rule_id"]
        assert shadow1["diff"]["added"] == [row["file_id"]]
        assert shadow2["diff"]["unchanged_count"] == 1
        assert shadow2["diff"]["added"] == []
