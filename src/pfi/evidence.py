from __future__ import annotations

import json
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree

from .db import Ledger
from .util import canonical_json, stable_hash, utc_now


PLAIN_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".css", ".js", ".ts", ".py", ".swift", ".c", ".h", ".cpp",
    ".hpp", ".java", ".kt", ".rs", ".go", ".sh", ".zsh", ".fish", ".sql", ".toml", ".ini",
}


def _file_path(ledger: Ledger, row: Any) -> Path:
    root = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (row["root_id"],)).fetchone()
    return Path(root["path"]) / row["relative_path"]


def _read_plain(path: Path, max_bytes: int) -> str:
    data = path.read_bytes()[:max_bytes]
    return data.decode("utf-8", errors="replace")


def _read_pdf(path: Path, timeout: int) -> str:
    completed = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        check=True,
        capture_output=True,
        timeout=timeout,
    )
    return completed.stdout.decode("utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        document = archive.read("word/document.xml")
    root = ElementTree.fromstring(document)
    return " ".join(text.strip() for text in root.itertext() if text.strip())


def extract_text(path: Path, *, max_bytes: int = 2_000_000, timeout: int = 45) -> tuple[str, str]:
    extension = path.suffix.lower()
    if extension in PLAIN_TEXT_EXTENSIONS:
        return _read_plain(path, max_bytes), "builtin-text"
    if extension == ".pdf":
        return _read_pdf(path, timeout)[:max_bytes], "pdftotext"
    if extension == ".docx":
        return _read_docx(path)[:max_bytes], "builtin-docx"
    raise ValueError(f"no text extractor for {extension or 'extensionless file'}")


def put_artifact(
    ledger: Ledger,
    *,
    file_id: str,
    kind: str,
    provider: str,
    model: str,
    version: str,
    payload: dict[str, Any],
    confidence: float | None = None,
    config: dict[str, Any] | None = None,
    input_hash: str | None = None,
    status: str = "completed",
) -> str:
    row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (file_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown file_id: {file_id}")
    config_hash = stable_hash(config or {})
    effective_input_hash = input_hash or row["content_sha256"] or stable_hash(
        {"size": row["byte_size"], "mtime_ns": row["mtime_ns"]}
    )
    existing = ledger.connection.execute(
        """
        SELECT artifact_id FROM artifacts
        WHERE file_id=? AND kind=? AND provider=? AND model=? AND version=? AND config_hash=? AND input_hash=?
        """,
        (file_id, kind, provider, model, version, config_hash, effective_input_hash),
    ).fetchone()
    artifact_id = existing["artifact_id"] if existing else str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO artifacts(
            artifact_id, file_id, content_sha256, kind, provider, model, version,
            config_hash, input_hash, status, confidence, payload_json, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_id, kind, provider, model, version, config_hash, input_hash)
        DO UPDATE SET status=excluded.status, confidence=excluded.confidence,
                      payload_json=excluded.payload_json, created_at=excluded.created_at
        """,
        (
            artifact_id, file_id, row["content_sha256"], kind, provider, model, version,
            config_hash, effective_input_hash, status, confidence, canonical_json(payload), utc_now(),
        ),
    )
    return artifact_id


def enrich_text(
    ledger: Ledger,
    *,
    selection_id: str | None = None,
    root_id: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    params: list[Any] = []
    if selection_id:
        sql = """
            SELECT f.* FROM files f
            JOIN selection_items si ON si.file_id=f.file_id
            WHERE si.selection_id=? AND f.status='active'
            ORDER BY si.ordinal
        """
        params.append(selection_id)
    else:
        sql = "SELECT * FROM files WHERE status='active'"
        if root_id:
            sql += " AND root_id=?"
            params.append(root_id)
        sql += " ORDER BY relative_path"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    rows = ledger.connection.execute(sql, params).fetchall()
    job_id = str(uuid.uuid4())
    now = utc_now()
    request = {"selection_id": selection_id, "root_id": root_id, "limit": limit}
    ledger.connection.execute(
        """
        INSERT INTO jobs(job_id, kind, provider, model, state, request_json, total_items, created_at, started_at)
        VALUES(?, 'text-extraction', 'pfi', 'mixed-native', 'running', ?, ?, ?, ?)
        """,
        (job_id, canonical_json(request), len(rows), now, now),
    )
    ledger.connection.commit()
    completed = 0
    failures: list[dict[str, str]] = []
    for row in rows:
        path = _file_path(ledger, row)
        try:
            text, provider = extract_text(path)
            put_artifact(
                ledger,
                file_id=row["file_id"],
                kind="text.extract",
                provider=provider,
                model="native",
                version="1",
                payload={"text": text, "character_count": len(text)},
            )
            ledger.refresh_fts(row["file_id"], path.name, row["relative_path"], text)
            completed += 1
        except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
            failures.append({"file_id": row["file_id"], "path": str(path), "error": str(exc)})
        ledger.connection.execute(
            "UPDATE jobs SET completed_items=?, failed_items=? WHERE job_id=?",
            (completed, len(failures), job_id),
        )
        ledger.connection.commit()
    state = "completed" if not failures else ("partially_completed" if completed else "failed")
    ledger.connection.execute(
        "UPDATE jobs SET state=?, completed_at=?, error=? WHERE job_id=?",
        (state, utc_now(), canonical_json(failures[:25]) if failures else None, job_id),
    )
    ledger.connection.commit()
    return {
        "job_id": job_id,
        "state": state,
        "completed_items": completed,
        "failed_items": len(failures),
        "failures": failures[:25],
    }


def import_artifacts(ledger: Ledger, path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve(strict=True)
    imported = 0
    errors: list[dict[str, Any]] = []
    for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            put_artifact(
                ledger,
                file_id=item["file_id"],
                kind=item["kind"],
                provider=item["provider"],
                model=item.get("model", "external-agent"),
                version=str(item.get("version", "1")),
                payload=item["payload"],
                confidence=item.get("confidence"),
                config=item.get("config"),
                input_hash=item.get("input_hash"),
                status=item.get("status", "completed"),
            )
            imported += 1
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            errors.append({"line": line_number, "error": str(exc)})
    ledger.connection.commit()
    return {"imported_count": imported, "error_count": len(errors), "errors": errors[:25]}


def list_artifacts(ledger: Ledger, file_id: str) -> list[dict[str, Any]]:
    rows = ledger.connection.execute(
        "SELECT * FROM artifacts WHERE file_id=? ORDER BY created_at DESC", (file_id,)
    ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        results.append(item)
    return results


def query_artifacts(
    ledger: Ledger,
    *,
    kind: str,
    root_id: str | None = None,
    decision: str | None = None,
    provider: str | None = None,
    minimum_confidence: float | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    params: list[Any] = [kind]
    sql = """
        SELECT a.*, f.relative_path, f.byte_size, f.mime_type, f.root_id, r.path AS root_path
        FROM artifacts a JOIN files f ON f.file_id=a.file_id JOIN roots r ON r.root_id=f.root_id
        WHERE a.kind=? AND a.status='completed' AND f.status='active'
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    if provider:
        sql += " AND a.provider=?"
        params.append(provider)
    if minimum_confidence is not None:
        sql += " AND a.confidence>=?"
        params.append(minimum_confidence)
    sql += " ORDER BY a.created_at DESC"
    rows = ledger.connection.execute(sql, params).fetchall()
    items: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    for row in rows:
        if row["file_id"] in seen_files:
            continue
        payload = json.loads(row["payload_json"])
        if decision is not None and payload.get("decision") != decision:
            continue
        seen_files.add(row["file_id"])
        items.append(
            {
                "file_id": row["file_id"],
                "root_id": row["root_id"],
                "relative_path": row["relative_path"],
                "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
                "kind": row["kind"],
                "provider": row["provider"],
                "model": row["model"],
                "version": row["version"],
                "confidence": row["confidence"],
                "payload": payload,
                "created_at": row["created_at"],
            }
        )
        if len(items) >= max(1, min(limit, 500)):
            break
    return {
        "kind": kind,
        "decision": decision,
        "provider": provider,
        "minimum_confidence": minimum_confidence,
        "count": len(items),
        "items": items,
    }


def records_for_agent_review(
    ledger: Ledger, selection_id: str, *, kind: str, limit: int = 50
) -> Iterable[dict[str, Any]]:
    rows = ledger.connection.execute(
        """
        SELECT f.*, r.path AS root_path FROM files f
        JOIN selection_items si ON si.file_id=f.file_id
        JOIN roots r ON r.root_id=f.root_id
        WHERE si.selection_id=? AND f.status='active'
        ORDER BY si.ordinal LIMIT ?
        """,
        (selection_id, limit),
    ).fetchall()
    for row in rows:
        yield {
            "file_id": row["file_id"],
            "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
            "requested_kind": kind,
            "content_sha256": row["content_sha256"],
            "byte_size": row["byte_size"],
            "mtime_ns": row["mtime_ns"],
        }
