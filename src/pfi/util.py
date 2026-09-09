from __future__ import annotations

import ctypes
import hashlib
import json
import mimetypes
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_file(path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fast_probe_hash(path: Path | str, file_size: int | None = None) -> str:
    path_obj = Path(path)
    if file_size is None:
        file_size = path_obj.stat().st_size
    threshold = 128 * 1024
    if file_size <= threshold:
        return sha256_file(path_obj)
    chunk = 64 * 1024
    hasher = hashlib.sha256()
    hasher.update(f"size:{file_size}:".encode("ascii"))
    with open(path_obj, "rb") as f:
        head = f.read(chunk)
        hasher.update(head)
        f.seek(max(0, file_size - chunk))
        tail = f.read(chunk)
        hasher.update(tail)
    return hasher.hexdigest()


def normalized_path(path: str | Path, *, strict: bool = True) -> Path:
    return Path(path).expanduser().resolve(strict=strict)


def mime_for(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def fts_expression(query: str) -> str:
    tokens = re.findall(r"[\w@.+:/-]+", query, flags=re.UNICODE)
    if not tokens:
        return ""
    return " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)


def ensure_relative_destination(value: str) -> str:
    candidate = Path(value)
    if candidate.is_absolute() or not candidate.parts or ".." in candidate.parts:
        raise ValueError(f"destination must be a relative path without '..': {value}")
    normalized = os.path.normpath(str(candidate))
    if normalized in {"", "."}:
        raise ValueError("destination must include a filename")
    return normalized


def json_lines(values: Iterable[dict[str, Any]]) -> str:
    return "\n".join(canonical_json(value) for value in values)


def apfs_clone(src: Path, dst: Path) -> bool:
    try:
        libc = ctypes.cdll.LoadLibrary(None)
        if not hasattr(libc, "clonefile"):
            return False
        ret = libc.clonefile(str(src).encode("utf-8"), str(dst).encode("utf-8"), 0)
        return ret == 0
    except Exception:
        return False

