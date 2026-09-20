from __future__ import annotations

import hashlib
import json
import os
import stat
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
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"text input exceeds extraction ceiling {max_bytes} bytes")
    return data.decode("utf-8", errors="replace")


def _read_regular_bytes_with_hash(
    path: Path, *, max_bytes: int | None = None, collect: bool = True,
) -> tuple[bytes, str]:
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("text input is not a regular file")
        digest = hashlib.sha256()
        chunks = []
        total = 0
        while chunk := os.read(descriptor, 1024 * 1024):
            total += len(chunk)
            if max_bytes is not None and total > max_bytes:
                raise ValueError(f"text input exceeds extraction ceiling {max_bytes} bytes")
            if collect:
                chunks.append(chunk)
            digest.update(chunk)
        after = os.fstat(descriptor)
        identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if identity_before != identity_after:
            raise ValueError("text input changed during extraction")
        path_after = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(path_after.st_mode) or (
            path_after.st_dev, path_after.st_ino, path_after.st_size, path_after.st_mtime_ns
        ) != identity_after:
            raise ValueError("text input changed during extraction")
        return b"".join(chunks), digest.hexdigest()
    finally:
        os.close(descriptor)


def _read_pdf(path: Path, timeout: int, max_bytes: int, max_pages: int) -> str:
    info = subprocess.run(
        ["pdfinfo", str(path)], check=True, capture_output=True, text=True, timeout=timeout
    )
    pages = next(
        (int(line.split(":", 1)[1].strip()) for line in info.stdout.splitlines() if line.startswith("Pages:")),
        None,
    )
    if pages is None:
        raise ValueError("pdfinfo did not report a page count")
    if pages > max_pages:
        raise ValueError(f"PDF has {pages} pages, above extraction ceiling {max_pages}")
    process = subprocess.Popen(
        ["pdftotext", "-layout", str(path), "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        output = process.stdout.read(max_bytes + 1)
        if len(output) > max_bytes:
            process.kill()
            raise ValueError(f"PDF text exceeds extraction ceiling {max_bytes} bytes")
        return_code = process.wait(timeout=timeout)
        if return_code != 0:
            raise subprocess.CalledProcessError(return_code, process.args)
    except Exception:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise
    return output.decode("utf-8", errors="replace")


def _read_docx(path: Path, max_bytes: int) -> str:
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > max_bytes:
            raise ValueError(f"DOCX XML exceeds extraction ceiling {max_bytes} bytes")
        document = archive.read("word/document.xml")
    root = ElementTree.fromstring(document)
    return " ".join(text.strip() for text in root.itertext() if text.strip())


def extract_text(
    path: Path, *, max_bytes: int = 2_000_000, timeout: int = 45,
    max_pdf_pages: int = 100,
) -> tuple[str, str]:
    extension = path.suffix.lower()
    if extension in PLAIN_TEXT_EXTENSIONS:
        return _read_plain(path, max_bytes), "builtin-text"
    if extension == ".pdf":
        return _read_pdf(path, timeout, max_bytes, max_pdf_pages), "pdftotext"
    if extension == ".docx":
        return _read_docx(path, max_bytes), "builtin-docx"
    raise ValueError(f"no text extractor for {extension or 'extensionless file'}")


def extract_text_verified(
    path: Path, *, max_bytes: int = 2_000_000, timeout: int = 45,
    max_pdf_pages: int = 100,
) -> tuple[str, str, str]:
    """Extract text and bind it to the source bytes actually read.

    Plain-text formats are decoded from the same no-follow descriptor used to
    calculate SHA-256. Container/PDF formats are bracketed by stable source
    hashes so a changed source is refused rather than committed under an old
    catalog identity.
    """
    extension = path.suffix.lower()
    if extension in PLAIN_TEXT_EXTENSIONS:
        data, source_sha256 = _read_regular_bytes_with_hash(path, max_bytes=max_bytes)
        return data.decode("utf-8", errors="replace"), "builtin-text", source_sha256
    _, before_sha256 = _read_regular_bytes_with_hash(path, collect=False)
    text, extractor = extract_text(
        path, max_bytes=max_bytes, timeout=timeout, max_pdf_pages=max_pdf_pages,
    )
    _, after_sha256 = _read_regular_bytes_with_hash(path, collect=False)
    if before_sha256 != after_sha256:
        raise ValueError("text input changed during extraction")
    return text, extractor, after_sha256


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
    config_hash: str | None = None,
    input_hash: str | None = None,
    status: str = "completed",
    provider_release_id: str | None = None,
    content_scope: bool = False,
    result_hash: str | None = None,
) -> str:
    row = ledger.connection.execute("SELECT * FROM files WHERE file_id=?", (file_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown file_id: {file_id}")
    effective_config_hash = config_hash or stable_hash(config or {})
    effective_input_hash = input_hash or row["content_sha256"] or stable_hash(
        {"size": row["byte_size"], "mtime_ns": row["mtime_ns"]}
    )
    payload_json = canonical_json(payload)
    effective_result_hash = result_hash or stable_hash(
        {
            "status": status,
            "confidence": confidence,
            "payload": payload,
        }
    )
    content_evidence_id = None
    if content_scope:
        if not row["content_sha256"] or row["content_sha256"].startswith("probe:"):
            raise ValueError(
                "content-scoped evidence requires verified SHA-256 content identity, not a probe hash"
            )
        existing_content = ledger.connection.execute(
            """
            SELECT content_evidence_id FROM content_evidence
            WHERE content_sha256=? AND kind=? AND provider=? AND model=? AND version=?
              AND config_hash=? AND input_hash=? AND result_hash=?
            """,
            (
                row["content_sha256"], kind, provider, model, version,
                effective_config_hash, effective_input_hash, effective_result_hash,
            ),
        ).fetchone()
        content_evidence_id = (
            existing_content["content_evidence_id"] if existing_content else str(uuid.uuid4())
        )
        ledger.connection.execute(
            """
            INSERT OR IGNORE INTO content_evidence(
                content_evidence_id, content_sha256, kind, provider, provider_release_id,
                model, version, config_hash, input_hash, status, confidence,
                payload_json, result_hash, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                content_evidence_id, row["content_sha256"], kind, provider,
                provider_release_id, model, version, effective_config_hash,
                effective_input_hash, status, confidence, payload_json,
                effective_result_hash, utc_now(),
            ),
        )
    existing = ledger.connection.execute(
        """
        SELECT artifact_id FROM artifacts
        WHERE file_id=? AND kind=? AND provider=? AND model=? AND version=?
          AND config_hash=? AND input_hash=? AND result_hash=?
        """,
        (
            file_id, kind, provider, model, version, effective_config_hash,
            effective_input_hash, effective_result_hash,
        ),
    ).fetchone()
    if existing:
        return existing["artifact_id"]
    generation = ledger.connection.execute(
        """
        SELECT COALESCE(MAX(generation), 0) + 1 FROM artifacts
        WHERE file_id=? AND kind=? AND provider=? AND model=? AND version=?
          AND config_hash=? AND input_hash=?
        """,
        (file_id, kind, provider, model, version, effective_config_hash, effective_input_hash),
    ).fetchone()[0]
    artifact_id = str(uuid.uuid4())
    ledger.connection.execute(
        """
        INSERT INTO artifacts(
            artifact_id, file_id, content_sha256, kind, provider, provider_release_id,
            model, version, config_hash, input_hash, status, confidence, payload_json,
            result_hash, generation, content_evidence_id, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            artifact_id, file_id, row["content_sha256"], kind, provider,
            provider_release_id, model, version, effective_config_hash,
            effective_input_hash, status, confidence, payload_json,
            effective_result_hash, generation, content_evidence_id, utc_now(),
        ),
    )
    return artifact_id


def reuse_content_evidence(
    ledger: Ledger,
    *,
    file_id: str,
    kind: str,
    provider: str,
    provider_release_id: str,
    job_id: str | None = None,
    max_total_segments: int | None = None,
) -> str | None:
    """Materialize immutable byte-derived evidence for another file occurrence."""
    file_row = ledger.connection.execute(
        "SELECT content_sha256 FROM files WHERE file_id=? AND status='active'", (file_id,)
    ).fetchone()
    if (
        file_row is None
        or not file_row["content_sha256"]
        or file_row["content_sha256"].startswith("probe:")
    ):
        # A probe key is not verified content identity; nothing can be reused.
        return None
    evidence = ledger.connection.execute(
        """
        SELECT * FROM content_evidence
        WHERE content_sha256=? AND kind=? AND provider=? AND provider_release_id=?
          AND status='completed'
        ORDER BY created_at DESC LIMIT 1
        """,
        (file_row["content_sha256"], kind, provider, provider_release_id),
    ).fetchone()
    if evidence is None:
        return None
    artifact_id = put_artifact(
        ledger,
        file_id=file_id,
        kind=evidence["kind"],
        provider=evidence["provider"],
        provider_release_id=evidence["provider_release_id"],
        model=evidence["model"],
        version=evidence["version"],
        payload=json.loads(evidence["payload_json"]),
        confidence=evidence["confidence"],
        config_hash=evidence["config_hash"],
        input_hash=evidence["input_hash"],
        status=evidence["status"],
        content_scope=True,
        result_hash=evidence["result_hash"],
    )
    source_vector = ledger.connection.execute(
        """
        SELECT v.* FROM vector_artifacts v
        JOIN artifacts a ON a.artifact_id=v.artifact_id
        WHERE a.content_evidence_id=? ORDER BY a.created_at LIMIT 1
        """,
        (evidence["content_evidence_id"],),
    ).fetchone()
    if source_vector is not None:
        ledger.connection.execute(
            """
            INSERT OR IGNORE INTO vector_artifacts(
                vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()), artifact_id, source_vector["dims"], source_vector["dtype"],
                source_vector["normalization"], source_vector["vector_blob"], utc_now(),
            ),
        )
    source_segments = ledger.connection.execute(
        """
        SELECT sv.* FROM segment_vector_artifacts sv
        JOIN artifacts a ON a.artifact_id=sv.artifact_id
        WHERE a.content_evidence_id=? ORDER BY a.created_at, sv.ordinal
        """,
        (evidence["content_evidence_id"],),
    ).fetchall()
    if source_segments:
        if job_id is not None and max_total_segments is not None:
            existing_count = ledger.connection.execute(
                "SELECT COUNT(*) FROM segment_vector_artifacts WHERE job_id=?", (job_id,)
            ).fetchone()[0]
            if existing_count + len(source_segments) > max_total_segments:
                raise ValueError(
                    f"segment job would store {existing_count + len(source_segments)} vectors above explicit limit {max_total_segments}"
                )
        for source in source_segments:
            ledger.connection.execute(
                """
                INSERT OR IGNORE INTO segment_vector_artifacts(
                    segment_vector_id, artifact_id, job_id, ordinal, source_kind,
                    character_start, character_end, text_sha256, token_count, dims,
                    dtype, normalization, vector_blob, created_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), artifact_id, job_id, source["ordinal"], source["source_kind"],
                    source["character_start"], source["character_end"], source["text_sha256"],
                    source["token_count"], source["dims"], source["dtype"], source["normalization"],
                    source["vector_blob"], utc_now(),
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
