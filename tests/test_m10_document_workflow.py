from __future__ import annotations

import json
import sys
from pathlib import Path

from pfi.db import Ledger
from pfi.evaluation import create_eval_set, register_model_release, run_evaluation
from pfi.jobs import create_evidence_job, register_policy, register_provider, run_job
from pfi.knowledge import artifact_provenance, evidence_coverage, register_workflow
from pfi.plans import apply_proposal, create_approval, preflight, undo_transaction
from pfi.scanner import scan_root
from pfi.search import create_selection
from pfi.specs import compile_organization_spec, run_query_spec
from pfi.summaries import evidence_summary, job_summary, selection_summary


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "m10" / "document-workflow.v1.json"
OCR_PROVIDER = Path(__file__).parents[1] / "examples" / "providers" / "m10_fixture_local_ocr.py"


def _fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _materialize_fixture(root: Path, definition: dict) -> dict[str, str]:
    expected_text: dict[str, str] = {}
    for document in definition["documents"]:
        path = root / document["relative_path"]
        if document["kind"] in {"scanned_image", "scanned_pdf"}:
            path.write_bytes(bytes.fromhex(document["bytes_hex"]))
            continue
        if document["kind"] == "native_text_long":
            text = document["text_prefix"] + document["repeat_line"] * document["repeat_count"]
        else:
            text = document["text"]
        path.write_text(text, encoding="utf-8")
        expected_text[document["relative_path"]] = text
    return expected_text


def test_m10_document_workflow_has_hash_bound_provenance_and_bounded_summaries(tmp_path: Path) -> None:
    """A document agent sees compact handles first; document bodies stay in evidence.

    The fixture OCR process stands in only for a local Vision invocation.  It
    tests the contract and persistence boundary on every host, while the native
    Apple Vision provider remains separately build-validated on macOS.
    """
    definition = _fixture()
    assert definition["schema_version"] == 1
    root = tmp_path / "public-document-fixtures"
    root.mkdir()
    expected_text = _materialize_fixture(root, definition)

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1,
            "name": "m10-document-fixture",
            "version": "1",
            "description": "Public M10 acceptance: extract native text and OCR scanned images locally.",
            "requirements": [
                {
                    "kind": "text.extract",
                    "provider": "native-text",
                    "applies_to": {"extensions": [".txt"], "requires_content_sha256": True},
                    "config": {"evidence_scope": "content"},
                },
                {
                    "kind": "document.ocr",
                    "provider": "fixture-local-ocr",
                    "applies_to": {"extensions": [".png", ".pdf"], "requires_content_sha256": True},
                    "config": {"evidence_scope": "content", "structured_output": ["text", "paragraphs", "tables", "lists"]},
                },
            ],
        })
        register_provider(ledger, {
            "schema_version": 1,
            "provider_id": "native-text",
            "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract", "local": True}],
            "config": {"max_extracted_bytes": 16_384},
        })
        register_provider(ledger, {
            "schema_version": 1,
            "provider_id": "fixture-local-ocr",
            "adapter": "command-json",
            "capabilities": [{"kind": "document.ocr", "local": True, "privacy": "local"}],
            "config": {"command": [sys.executable, str(OCR_PROVIDER)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 1, "max_batch_input_bytes": 1024 * 1024, "estimated_peak_item_bytes": 1024},
        })
        register_policy(ledger, {
            "name": "m10-local-fixture",
            "version": "1",
            "tiers": [
                {"provider": "native-text", "kinds": ["text.extract"]},
                {"provider": "fixture-local-ocr", "kinds": ["document.ocr"], "minimum_confidence": 0.7},
            ],
        })

        # Agent planning starts from bounded metadata, never a concatenated
        # corpus.  The only way to obtain a body is via a deliberate artifact
        # inspection handle after the plan is scoped.
        before = evidence_summary(ledger, "m10-document-fixture", root_id=scan["root_id"], limit=2, max_bytes=4096)
        assert before["need_count"] == 4
        assert before["byte_count"] <= 4096 and before["truncated"] is True
        assert all("payload" not in item for item in before["items"])
        selection = selection_summary(ledger, create_selection(
            ledger,
            file_ids=[row["file_id"] for row in ledger.connection.execute("SELECT file_id FROM files ORDER BY relative_path")],
            query={"reason": "public M10 document fixture"},
            root_id=scan["root_id"],
        )["selection_id"], limit=2, max_bytes=4096)
        assert selection["byte_count"] <= 4096
        assert all("content_sha256" in item and "payload" not in item for item in selection["items"])

        job = create_evidence_job(
            ledger, workflow="m10-document-fixture", policy="m10-local-fixture", root_id=scan["root_id"]
        )
        assert run_job(ledger, job["job_id"], worker_id="pytest-m10", resource_profile="interactive")["state"] == "completed"
        assert evidence_coverage(ledger, workflow="m10-document-fixture", root_id=scan["root_id"])["ready"] is True

        summary = job_summary(ledger, job["job_id"], limit=2, max_bytes=4096)
        assert summary["state"] == "completed" and summary["byte_count"] <= 4096
        assert all("payload" not in item for item in summary["items"])

        rows = ledger.connection.execute(
            """
            SELECT a.*, f.relative_path, f.content_sha256 FROM artifacts a
            JOIN files f ON f.file_id=a.file_id ORDER BY f.relative_path
            """
        ).fetchall()
        assert len(rows) == 4
        for row in rows:
            assert row["input_hash"] == row["content_sha256"]
            provenance = artifact_provenance(ledger, row["artifact_id"])
            assert any(
                input_row["role"] == "source:file"
                and input_row["input_file_id"] == row["file_id"]
                and input_row["input_hash"] == row["content_sha256"]
                for input_row in provenance["inputs"]
            )

        payloads = {row["relative_path"]: json.loads(row["payload_json"]) for row in rows}
        assert payloads["native-note.txt"]["text"] == expected_text["native-note.txt"]
        assert payloads["mixed-long-document.txt"]["text"] == expected_text["mixed-long-document.txt"]
        assert len(payloads["mixed-long-document.txt"]["text"]) >= 6000
        expected_ocr = {
            document["relative_path"]: document["ocr_result"]
            for document in definition["documents"] if "ocr_result" in document
        }
        assert payloads["scanned-receipt.png"] == expected_ocr["scanned-receipt.png"]
        assert payloads["scanned-receipt.pdf"] == expected_ocr["scanned-receipt.pdf"]
        assert payloads["scanned-receipt.pdf"]["pages"] == [{
            "page_index": 1,
            "character_start": 0,
            "character_end": 38,
            "text": "Cedar Market\nReceipt 0042\nTotal $18.50",
            "confidence": 0.98,
        }]
        assert ledger.connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_m10_document_workflow_moves_only_a_reviewed_ocr_selection_and_undoes(tmp_path: Path) -> None:
    """Document evidence scopes a recoverable transaction; it never authorizes one."""
    definition = _fixture()
    root = tmp_path / "public-document-fixtures"
    root.mkdir()
    _materialize_fixture(root, definition)

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        register_workflow(ledger, {
            "schema_version": 1,
            "name": "m10-document-fixture",
            "version": "1",
            "requirements": [
                {"kind": "text.extract", "provider": "native-text", "applies_to": {"extensions": [".txt"]}},
                {"kind": "document.ocr", "provider": "fixture-local-ocr", "applies_to": {"extensions": [".png"]}},
            ],
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "native-text", "adapter": "builtin-text",
            "capabilities": [{"kind": "text.extract", "local": True}],
            "config": {"max_extracted_bytes": 16_384},
        })
        register_provider(ledger, {
            "schema_version": 1, "provider_id": "fixture-local-ocr", "adapter": "command-json",
            "capabilities": [{"kind": "document.ocr", "local": True, "privacy": "local"}],
            "config": {"command": [sys.executable, str(OCR_PROVIDER)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 1, "max_batch_input_bytes": 1024 * 1024, "estimated_peak_item_bytes": 1024},
        })
        register_policy(ledger, {
            "name": "m10-local-fixture", "version": "1",
            "tiers": [
                {"provider": "native-text", "kinds": ["text.extract"]},
                {"provider": "fixture-local-ocr", "kinds": ["document.ocr"], "minimum_confidence": 0.7},
            ],
        })
        job = create_evidence_job(
            ledger, workflow="m10-document-fixture", policy="m10-local-fixture", root_id=scan["root_id"]
        )
        assert run_job(ledger, job["job_id"], worker_id="pytest-m10", resource_profile="interactive")["state"] == "completed"

        # This deterministic query selects the OCR evidence only. It is an
        # immutable review handle, not an instruction to mutate the root.
        queried = run_query_spec(ledger, {
            "schema_version": 1, "root": str(root),
            "include": [{"op": "evidence", "kind": "document.ocr", "provider": "fixture-local-ocr"}],
            "exclude": [],
        })
        assert queried["count"] == 1
        selection_id = queried["selection"]["selection_id"]
        selection = selection_summary(ledger, selection_id, limit=8, max_bytes=4096)
        assert selection["profile"]["file_count"] == 1
        assert all("payload" not in item for item in selection["items"])

        compiled = compile_organization_spec(ledger, {
            "schema_version": 1, "selection_id": selection_id,
            "summary": "Review and file the public fixture receipt",
            "rules": [{
                "name": "receipt", "when": [], "action": "move",
                "destination_folder": "Finance/Receipts", "reason": "reviewed OCR receipt evidence",
            }],
        })
        proposal = compiled["proposal"]
        assert proposal["operation_count"] == 1
        assert ledger.connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0
        assert preflight(ledger, proposal["proposal_id"])["ok"] is True

        receipt = root / "scanned-receipt.png"
        approval = create_approval(
            ledger, proposal["proposal_id"], proposal["plan_hash"], actor="pytest-m10",
            effects=["move"], max_items=1, max_bytes=receipt.stat().st_size,
        )
        transaction = apply_proposal(
            ledger, proposal["proposal_id"], approval["approval_id"], actor="pytest-m10"
        )
        destination = root / "Finance" / "Receipts" / receipt.name
        assert transaction["state"] == "completed"
        assert destination.exists() and not receipt.exists()
        assert (root / "native-note.txt").exists() and (root / "mixed-long-document.txt").exists()

        undone = undo_transaction(
            ledger, transaction["transaction_id"], transaction["transaction_id"], actor="pytest-m10"
        )
        assert undone["state"] == "undone"
        assert receipt.exists() and not destination.exists()


def test_m10_scanned_pdf_fixture_is_hash_pinned_for_local_ocr_evaluation(tmp_path: Path) -> None:
    """The PDF route has a local, no-download evaluation seam before model selection."""
    definition = _fixture()
    scanned_pdf = next(document for document in definition["documents"] if document["kind"] == "scanned_pdf")
    root = tmp_path / "public-scanned-pdf-fixture"
    root.mkdir()
    _materialize_fixture(root, {"documents": [scanned_pdf]})

    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        scan = scan_root(ledger, root, hash_all=True)
        file_id = ledger.connection.execute("SELECT file_id FROM files").fetchone()["file_id"]
        register_provider(ledger, {
            "schema_version": 1,
            "provider_id": "fixture-local-ocr",
            "adapter": "command-json",
            "capabilities": [{"kind": "document.ocr", "local": True, "privacy": "local"}],
            "config": {"command": [sys.executable, str(OCR_PROVIDER)], "timeout_seconds": 5},
            "resources": {"max_batch_items": 1, "max_batch_input_bytes": 1024 * 1024, "estimated_peak_item_bytes": 1024},
        })
        release = register_model_release(ledger, {
            "provider_id": "fixture-local-ocr",
            "name": "fixture-local-ocr-pdf",
            "version": "1",
            "model_id": "fixture-local-ocr",
            "revision": "public-fixture-v1",
            "config": {"route": "pdf-page-locator"},
        })
        evaluation = create_eval_set(ledger, {
            "name": "public-scanned-pdf-ocr",
            "version": "1",
            "task": "ocr",
            "evidence_kind": "document.ocr",
            "items": [{
                "file_id": file_id,
                "annotation": {"text": scanned_pdf["ocr_result"]["text"], "fields": {"total": "18.50"}},
            }],
        })
        result = run_evaluation(ledger, evaluation["eval_set_id"], release["release_id"], resource_profile="interactive")
        assert result["state"] == "completed"
        assert result["metrics"]["character_error_rate"] == 0.0
        assert result["metrics"]["bytes_uploaded"] == 0
        assert scan["root_id"]
