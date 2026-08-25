from __future__ import annotations

import json
import math
import tomllib
import uuid
from array import array
from pathlib import Path
from typing import Any

from .db import Ledger
from .evidence import put_artifact
from .search import create_selection
from .util import canonical_json, stable_hash, utc_now


def _selected_rows(
    ledger: Ledger,
    *,
    selection_id: str | None = None,
    root_id: str | None = None,
    limit: int | None = None,
) -> list[Any]:
    params: list[Any] = []
    if selection_id:
        sql = """
            SELECT f.*, r.path AS root_path FROM files f
            JOIN selection_items si ON si.file_id=f.file_id
            JOIN roots r ON r.root_id=f.root_id
            WHERE si.selection_id=? AND f.status='active' ORDER BY si.ordinal
        """
        params.append(selection_id)
    else:
        sql = """
            SELECT f.*, r.path AS root_path FROM files f JOIN roots r ON r.root_id=f.root_id
            WHERE f.status='active'
        """
        if root_id:
            sql += " AND f.root_id=?"
            params.append(root_id)
        sql += " ORDER BY f.relative_path"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return ledger.connection.execute(sql, params).fetchall()


def _text_for_file(ledger: Ledger, row: Any) -> str:
    artifact = ledger.connection.execute(
        """
        SELECT payload_json FROM artifacts
        WHERE file_id=? AND kind='text.extract' AND status='completed'
        ORDER BY created_at DESC LIMIT 1
        """,
        (row["file_id"],),
    ).fetchone()
    if artifact:
        payload = json.loads(artifact["payload_json"])
        text = str(payload.get("text", "")).strip()
        if text:
            return text[:20_000]
    return row["relative_path"]


def embed_text(
    ledger: Ledger,
    *,
    model_name: str,
    device: str = "mps",
    selection_id: str | None = None,
    root_id: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError("install the optional ML dependencies with: pip install -e '.[ml]'") from exc
    rows = _selected_rows(ledger, selection_id=selection_id, root_id=root_id, limit=limit)
    if not rows:
        return {"embedded_count": 0, "model": model_name, "device": device}
    texts = [_text_for_file(ledger, row) for row in rows]
    model = SentenceTransformer(model_name, device=device)
    vectors = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=True)
    for row, vector in zip(rows, vectors, strict=True):
        packed = array("f", (float(value) for value in vector)).tobytes()
        ledger.connection.execute(
            """
            INSERT INTO vectors(file_id, kind, provider, model, version, dims, vector_blob, created_at)
            VALUES(?, 'text', 'sentence-transformers', ?, '1', ?, ?, ?)
            ON CONFLICT(file_id, kind, provider, model, version)
            DO UPDATE SET dims=excluded.dims, vector_blob=excluded.vector_blob, created_at=excluded.created_at
            """,
            (row["file_id"], model_name, len(vector), packed, utc_now()),
        )
    ledger.connection.commit()
    return {"embedded_count": len(rows), "model": model_name, "device": device, "dimensions": len(vectors[0])}


def semantic_search(
    ledger: Ledger,
    *,
    query: str,
    model_name: str,
    device: str = "mps",
    root_id: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError("install the optional ML dependencies with: pip install -e '.[ml]'") from exc
    model = SentenceTransformer(model_name, device=device)
    query_vector = [float(value) for value in model.encode([query], normalize_embeddings=True)[0]]
    params: list[Any] = [model_name]
    sql = """
        SELECT v.*, f.relative_path, f.byte_size, f.mime_type, r.path AS root_path
        FROM vectors v JOIN files f ON f.file_id=v.file_id JOIN roots r ON r.root_id=f.root_id
        WHERE v.kind='text' AND v.provider='sentence-transformers' AND v.model=? AND f.status='active'
    """
    if root_id:
        sql += " AND f.root_id=?"
        params.append(root_id)
    scored: list[tuple[float, Any]] = []
    for row in ledger.connection.execute(sql, params).fetchall():
        vector = array("f")
        vector.frombytes(row["vector_blob"])
        if len(vector) != len(query_vector):
            continue
        score = math.fsum(a * b for a, b in zip(query_vector, vector, strict=True))
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    items = [
        {
            "file_id": row["file_id"],
            "relative_path": row["relative_path"],
            "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
            "score": score,
            "why": f"text embedding similarity via {model_name}",
        }
        for score, row in scored[: max(1, min(limit, 200))]
    ]
    return {"query": query, "model": model_name, "device": device, "count": len(items), "items": items}


def _load_classifier(model_name: str, device: str):
    try:
        from transformers import pipeline
    except ImportError as exc:
        raise RuntimeError("install the optional ML dependencies with: pip install -e '.[ml]'") from exc
    return pipeline("image-classification", model=model_name, device=device)


def _unsafe_score(scores: list[dict[str, Any]], unsafe_labels: set[str]) -> float:
    normalized = {label.casefold() for label in unsafe_labels}
    matched = [float(item["score"]) for item in scores if str(item["label"]).casefold() in normalized]
    if not matched:
        available = sorted(str(item["label"]) for item in scores)
        raise ValueError(f"none of unsafe_labels matched model labels: {available}")
    return min(1.0, math.fsum(matched))


def run_sensitive_media_pipeline(
    ledger: Ledger,
    *,
    selection_id: str,
    config_path: str | Path,
) -> dict[str, Any]:
    config_file = Path(config_path).expanduser().resolve(strict=True)
    config = tomllib.loads(config_file.read_text(encoding="utf-8"))
    tiers = config.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        raise ValueError("pipeline config requires one or more [[tiers]]")
    rows = _selected_rows(ledger, selection_id=selection_id)
    image_rows = [row for row in rows if str(row["mime_type"]).startswith("image/")]
    unresolved = {row["file_id"]: row for row in image_rows}
    traces: dict[str, list[dict[str, Any]]] = {row["file_id"]: [] for row in image_rows}
    final: dict[str, str] = {}
    config_hash = stable_hash(config)
    job_id = str(uuid.uuid4())
    now = utc_now()
    ledger.connection.execute(
        """
        INSERT INTO jobs(job_id, kind, provider, model, state, request_json, total_items, created_at, started_at)
        VALUES(?, 'sensitive-media', 'pfi-escalator', 'configured-tiers', 'running', ?, ?, ?, ?)
        """,
        (job_id, canonical_json({"selection_id": selection_id, "config": str(config_file)}), len(image_rows), now, now),
    )
    ledger.connection.commit()

    for tier_index, tier in enumerate(tiers, start=1):
        if not unresolved:
            break
        adapter = str(tier.get("adapter", "agent-review"))
        tier_id = str(tier.get("id", f"tier-{tier_index}"))
        if adapter == "agent-review":
            for file_id in unresolved:
                traces[file_id].append({"tier": tier_id, "adapter": adapter, "decision": "ambiguous"})
            break
        if adapter != "hf-image-classification":
            raise ValueError(f"unsupported sensitive-media adapter: {adapter}")
        model_name = str(tier["model"])
        device = str(tier.get("device", "mps"))
        unsafe_labels = {str(label) for label in tier.get("unsafe_labels", [])}
        safe_threshold = float(tier.get("safe_threshold", 0.15))
        unsafe_threshold = float(tier.get("unsafe_threshold", 0.85))
        classifier = _load_classifier(model_name, device)
        tier_results: list[tuple[str, str]] = []
        for file_id, row in list(unresolved.items()):
            absolute = str(Path(row["root_path"]) / row["relative_path"])
            raw_scores = classifier(absolute, top_k=None)
            scores = [{"label": str(item["label"]), "score": float(item["score"])} for item in raw_scores]
            unsafe_score = _unsafe_score(scores, unsafe_labels)
            if unsafe_score <= safe_threshold:
                decision = "safe"
            elif unsafe_score >= unsafe_threshold:
                decision = "unsafe"
            else:
                decision = "ambiguous"
            trace = {
                "tier": tier_id,
                "adapter": adapter,
                "model": model_name,
                "unsafe_score": unsafe_score,
                "decision": decision,
                "scores": scores,
            }
            traces[file_id].append(trace)
            put_artifact(
                ledger,
                file_id=file_id,
                kind="classification.sensitive.tier",
                provider="transformers",
                model=model_name,
                version="1",
                config={"pipeline_config_hash": config_hash, "tier": tier_id},
                confidence=max(unsafe_score, 1.0 - unsafe_score),
                payload=trace,
            )
            tier_results.append((file_id, decision))
        for file_id, decision in tier_results:
            if decision != "ambiguous":
                final[file_id] = decision
                unresolved.pop(file_id, None)
        ledger.connection.commit()

    for file_id in traces:
        decision = final.get(file_id, "ambiguous")
        last_score = traces[file_id][-1].get("unsafe_score") if traces[file_id] else None
        confidence = None if last_score is None else max(float(last_score), 1.0 - float(last_score))
        put_artifact(
            ledger,
            file_id=file_id,
            kind="classification.sensitive",
            provider="pfi-escalator",
            model="configured-tiers",
            version="1",
            config={"pipeline_config_hash": config_hash},
            confidence=confidence,
            payload={"decision": decision, "trace": traces[file_id]},
        )
    ambiguous_ids = sorted(unresolved)
    ambiguous_selection = None
    if ambiguous_ids:
        ambiguous_selection = create_selection(
            ledger,
            file_ids=ambiguous_ids,
            query={"source": "sensitive-media-pipeline", "decision": "ambiguous", "job_id": job_id},
            root_id=rows[0]["root_id"] if rows and len({row["root_id"] for row in rows}) == 1 else None,
        )
    ledger.connection.execute(
        "UPDATE jobs SET state='completed', completed_items=?, failed_items=0, completed_at=? WHERE job_id=?",
        (len(image_rows), utc_now(), job_id),
    )
    ledger.connection.commit()
    counts = {"safe": 0, "unsafe": 0, "ambiguous": 0}
    for file_id in traces:
        counts[final.get(file_id, "ambiguous")] += 1
    return {
        "job_id": job_id,
        "selection_id": selection_id,
        "processed_images": len(image_rows),
        "counts": counts,
        "ambiguous_selection": ambiguous_selection,
    }

