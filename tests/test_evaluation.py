from __future__ import annotations

import json
from pathlib import Path

from pfi.db import Ledger
from pfi.evaluation import (
    add_eval_annotation,
    create_eval_set,
    eval_set_details,
    evaluation_report,
    import_eval_results,
    provider_benchmark,
    register_model_release,
    run_evaluation,
)
from pfi.jobs import register_provider
from pfi.scanner import scan_root


def _files(ledger: Ledger, root: Path) -> dict[str, str]:
    scan_root(ledger, root, hash_all=True)
    return {
        row["relative_path"]: row["file_id"]
        for row in ledger.connection.execute("SELECT relative_path, file_id FROM files")
    }


def test_pinned_release_eval_run_metrics_and_report(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "receipt.txt").write_text("Receipt from store", encoding="utf-8")
    (root / "invoice.txt").write_text("Invoice number 42", encoding="utf-8")
    worker = Path(__file__).parents[1] / "examples" / "providers" / "keyword_document_classifier.py"
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        files = _files(ledger, root)
        register_provider(
            ledger,
            {
                "schema_version": 1, "provider_id": "keyword", "adapter": "command-json",
                "capabilities": [{"kind": "classification.document"}],
                "config": {"command": ["/usr/bin/python3", str(worker)]},
            },
        )
        release = register_model_release(
            ledger,
            {
                "provider_id": "keyword", "name": "keyword-docs", "version": "1",
                "model_id": "keyword-docs", "revision": "fixture-1", "license": "test",
                "config": {"threshold": 0.5},
            },
        )
        register_provider(
            ledger,
            {
                "schema_version": 1, "provider_id": "keyword", "adapter": "command-json",
                "capabilities": [{"kind": "classification.document"}],
                "config": {"command": ["/usr/bin/python3", str(worker)], "timeout_seconds": 99},
            },
        )
        original_release = register_model_release(
            ledger,
            {
                "provider_id": "keyword", "name": "keyword-docs", "version": "1",
                "model_id": "keyword-docs", "revision": "fixture-1", "license": "test",
                "config": {"threshold": 0.5},
            },
        )
        assert original_release["release_hash"] == release["release_hash"]
        eval_set = create_eval_set(
            ledger,
            {
                "name": "documents", "version": "1", "task": "classification",
                "evidence_kind": "classification.document",
                "metrics": {"positive_label": "receipt"},
                "items": [
                    {"file_id": files["receipt.txt"], "annotation": {"label": "receipt"}},
                    {"file_id": files["invoice.txt"], "annotation": {"label": "invoice"}},
                ],
            },
        )
        repeated = create_eval_set(
            ledger,
            {
                "name": "documents", "version": "1", "task": "classification",
                "evidence_kind": "classification.document",
                "metrics": {"positive_label": "receipt"},
                "items": [
                    {"file_id": files["receipt.txt"], "annotation": {"label": "receipt"}},
                    {"file_id": files["invoice.txt"], "annotation": {"label": "invoice"}},
                ],
            },
        )
        assert repeated["eval_set_id"] == eval_set["eval_set_id"]

        run = run_evaluation(ledger, "documents@1", release["release_id"])
        assert run["state"] == "completed"
        assert run["metrics"]["accuracy"] == 1.0
        assert run["metrics"]["latency_ms"]["p95"] is not None
        report = evaluation_report(ledger, run["eval_run_id"])
        assert "# Evaluation: documents@1" in report["markdown"]
        assert "release_hash" in release
        benchmark = provider_benchmark(
            ledger, "documents@1", [release["release_id"]], repeat=2
        )
        assert benchmark["run_count"] == 2
        assert "without automatically selecting a winner" in benchmark["markdown"]


def test_external_results_and_correction_history_are_separate(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "image.jpg").write_bytes(b"not-an-image-but-hash-pinned")
    with Ledger(tmp_path / "state" / "ledger.sqlite3") as ledger:
        files = _files(ledger, root)
        register_provider(
            ledger,
            {"schema_version": 1, "provider_id": "review", "adapter": "external-agent", "capabilities": [{"kind": "classification.sensitive"}], "config": {}},
        )
        release = register_model_release(
            ledger,
            {
                "provider_id": "review", "name": "bounded-review", "version": "1",
                "model_id": "agent-review", "revision": "prompt-sha-fixture",
            },
        )
        eval_set = create_eval_set(
            ledger,
            {
                "name": "sensitive", "version": "1", "task": "classification",
                "evidence_kind": "classification.sensitive",
                "items": [{"file_id": files["image.jpg"], "annotation": {"label": "safe"}}],
            },
        )
        details = eval_set_details(ledger, eval_set["eval_set_id"])
        item_id = details["items"][0]["eval_item_id"]
        correction = add_eval_annotation(
            ledger, eval_item_id=item_id, value={"label": "safe"}, reason="double checked"
        )
        assert correction["supersedes"] is not None

        run = run_evaluation(ledger, eval_set["eval_set_id"], release["release_id"])
        assert run["state"] == "awaiting_external"
        results = tmp_path / "results.jsonl"
        results.write_text(
            json.dumps(
                {
                    "schema_version": 1, "eval_run_id": run["eval_run_id"],
                    "eval_item_id": item_id, "state": "completed",
                    "prediction": {"label": "safe"}, "confidence": 0.98,
                    "usage": {"input_tokens": 10, "output_tokens": 2, "api_cost_usd": 0.001, "bytes_uploaded": 25},
                    "privacy": {"scope": "cloud", "retention": "test"},
                }
            ) + "\n",
            encoding="utf-8",
        )
        imported = import_eval_results(ledger, results)
        assert imported["runs"][0]["state"] == "completed"
        assert imported["runs"][0]["metrics"]["api_cost_usd"] == 0.001
        assert ledger.connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 0
