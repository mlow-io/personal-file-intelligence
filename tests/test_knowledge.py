from __future__ import annotations

from pathlib import Path

from pfi.db import Ledger
from pfi.evidence import put_artifact
from pfi.knowledge import (
    add_correction,
    artifact_provenance,
    build_exact_duplicate_relationships,
    evidence_coverage,
    link_artifact_input,
    list_corrections,
    list_relationships,
    register_taxonomy,
    register_workflow,
)
from pfi.scanner import scan_root
from pfi.search import create_selection


def test_evidence_coverage_reports_missing_ready_stale_and_corrected(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    path = root / "photo.jpg"
    path.write_bytes(b"image-v1")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_row = ledger.connection.execute("SELECT * FROM files").fetchone()
        selection = create_selection(
            ledger, file_ids=[file_row["file_id"]], query={"reason": "test"}, root_id=scan["root_id"]
        )
        register_workflow(
            ledger,
            {
                "name": "safe-organize",
                "version": "1",
                "requirements": [
                    {
                        "kind": "classification.sensitive",
                        "minimum_confidence": 0.9,
                        "applies_to": {"mime_prefixes": ["image/"]},
                    }
                ],
            },
        )
        missing = evidence_coverage(
            ledger, workflow="safe-organize", selection_id=selection["selection_id"]
        )
        assert missing["ready"] is False
        assert missing["needs"][0]["state"] == "missing"

        put_artifact(
            ledger,
            file_id=file_row["file_id"],
            kind="classification.sensitive",
            provider="fixture",
            model="fixture",
            version="1",
            confidence=0.95,
            payload={"decision": "safe"},
        )
        ledger.connection.commit()
        ready = evidence_coverage(
            ledger, workflow="safe-organize", selection_id=selection["selection_id"]
        )
        assert ready["ready"] is True

        ledger.connection.execute(
            "UPDATE artifacts SET input_hash='old-input' WHERE file_id=?", (file_row["file_id"],)
        )
        ledger.connection.commit()
        stale = evidence_coverage(
            ledger, workflow="safe-organize", selection_id=selection["selection_id"]
        )
        assert stale["needs"][0]["state"] == "stale"

        correction = add_correction(
            ledger,
            file_id=file_row["file_id"],
            kind="classification.sensitive",
            value={"decision": "safe"},
            reason="owner review",
            actor="pytest",
        )
        corrected = evidence_coverage(
            ledger, workflow="safe-organize", selection_id=selection["selection_id"]
        )
        assert corrected["ready"] is True
        assert corrected["files"][0]["requirements"][0]["state"] == "corrected"
        assert list_corrections(ledger, file_row["file_id"])["corrections"][0]["correction_id"] == correction["correction_id"]


def test_taxonomy_provenance_and_exact_relationships(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_text("same", encoding="utf-8")
    (root / "b.txt").write_text("same", encoding="utf-8")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan_root(ledger, root, hash_all=True)
        rows = ledger.connection.execute("SELECT * FROM files ORDER BY relative_path").fetchall()
        taxonomy = register_taxonomy(
            ledger,
            {
                "name": "personal-documents",
                "version": "1",
                "definition": {"labels": ["finance", "health", "reference"]},
            },
        )
        assert taxonomy["definition_hash"]

        artifact_id = put_artifact(
            ledger,
            file_id=rows[0]["file_id"],
            kind="classification.topic",
            provider="fixture",
            model="fixture",
            version="1",
            payload={"label": "reference"},
        )
        ledger.connection.commit()
        link_artifact_input(
            ledger, artifact_id=artifact_id, role="source", input_file_id=rows[0]["file_id"]
        )
        provenance = artifact_provenance(ledger, artifact_id)
        assert provenance["inputs"][0]["input_file_id"] == rows[0]["file_id"]

        built = build_exact_duplicate_relationships(ledger)
        assert built == {"group_count": 1, "relationship_count": 1}
        relationships = list_relationships(ledger, rows[0]["file_id"])["relationships"]
        assert relationships[0]["authority"] == "exact"
        assert relationships[0]["relation_type"] == "exact-content-duplicate-of"
