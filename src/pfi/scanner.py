from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from .db import Ledger
from .util import mime_for, normalized_path, sha256_file, utc_now


def register_root(ledger: Ledger, path: str | Path) -> dict[str, Any]:
    root = normalized_path(path)
    if not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")
    row = ledger.connection.execute("SELECT * FROM roots WHERE path = ?", (str(root),)).fetchone()
    if row:
        return dict(row)
    root_id = str(uuid.uuid4())
    now = utc_now()
    ledger.connection.execute(
        "INSERT INTO roots(root_id, path, display_name, created_at) VALUES(?, ?, ?, ?)",
        (root_id, str(root), root.name or str(root), now),
    )
    ledger.connection.commit()
    return {
        "root_id": root_id,
        "path": str(root),
        "display_name": root.name or str(root),
        "created_at": now,
        "last_scan_at": None,
    }


def _existing_for_path(ledger: Ledger, root_id: str, relative_path: str):
    return ledger.connection.execute(
        "SELECT * FROM files WHERE root_id = ? AND relative_path = ?",
        (root_id, relative_path),
    ).fetchone()


def _rename_candidate(ledger: Ledger, root_path: Path, root_id: str, stat: os.stat_result):
    rows = ledger.connection.execute(
        "SELECT * FROM files WHERE root_id = ? AND device = ? AND inode = ? AND status = 'active'",
        (root_id, stat.st_dev, stat.st_ino),
    ).fetchall()
    missing = [row for row in rows if not (root_path / row["relative_path"]).exists()]
    return missing[0] if len(missing) == 1 else None


def scan_root(
    ledger: Ledger,
    path: str | Path,
    *,
    hash_all: bool = False,
    include_hidden: bool = False,
) -> dict[str, Any]:
    root_record = register_root(ledger, path)
    root_path = Path(root_record["path"])
    root_id = root_record["root_id"]
    scan_id = str(uuid.uuid4())
    started = utc_now()
    ledger.connection.execute(
        "INSERT INTO scans(scan_id, root_id, started_at, state) VALUES(?, ?, ?, 'running')",
        (scan_id, root_id, started),
    )
    ledger.connection.commit()

    discovered = 0
    hashed = 0
    errors: list[dict[str, str]] = []
    seen_ids: set[str] = set()

    for directory, dirnames, filenames in os.walk(root_path, followlinks=False):
        if not include_hidden:
            dirnames[:] = [name for name in dirnames if not name.startswith(".")]
            filenames = [name for name in filenames if not name.startswith(".")]
        for filename in filenames:
            absolute = Path(directory) / filename
            try:
                if absolute.is_symlink() or not absolute.is_file():
                    continue
                stat = absolute.stat()
                relative = str(absolute.relative_to(root_path))
                existing = _existing_for_path(ledger, root_id, relative)
                if existing is None:
                    existing = _rename_candidate(ledger, root_path, root_id, stat)
                file_id = existing["file_id"] if existing else str(uuid.uuid4())
                previous_hash = existing["content_sha256"] if existing else None
                unchanged = bool(
                    existing
                    and existing["byte_size"] == stat.st_size
                    and existing["mtime_ns"] == stat.st_mtime_ns
                )
                content_hash = previous_hash if unchanged else None
                if hash_all and content_hash is None:
                    content_hash = sha256_file(absolute)
                    hashed += 1
                    ledger.connection.execute(
                        "INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at) VALUES(?, ?, ?)",
                        (content_hash, stat.st_size, utc_now()),
                    )

                values = (
                    file_id,
                    root_id,
                    relative,
                    stat.st_dev,
                    stat.st_ino,
                    stat.st_size,
                    stat.st_mtime_ns,
                    stat.st_ctime_ns,
                    mime_for(absolute),
                    absolute.suffix.lower(),
                    content_hash,
                    "active",
                    existing["first_seen_at"] if existing else utc_now(),
                    utc_now(),
                    scan_id,
                )
                if existing:
                    ledger.connection.execute(
                        """
                        UPDATE files SET root_id=?, relative_path=?, device=?, inode=?, byte_size=?,
                            mtime_ns=?, ctime_ns=?, mime_type=?, extension=?, content_sha256=?,
                            status=?, first_seen_at=?, last_seen_at=?, last_scan_id=?
                        WHERE file_id=?
                        """,
                        values[1:] + (file_id,),
                    )
                else:
                    ledger.connection.execute(
                        """
                        INSERT INTO files(
                            file_id, root_id, relative_path, device, inode, byte_size,
                            mtime_ns, ctime_ns, mime_type, extension, content_sha256,
                            status, first_seen_at, last_seen_at, last_scan_id
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        values,
                    )
                ledger.refresh_fts(file_id, absolute.name, relative)
                seen_ids.add(file_id)
                discovered += 1
                if discovered % 250 == 0:
                    ledger.connection.commit()
            except (OSError, ValueError) as exc:
                errors.append({"path": str(absolute), "error": str(exc)})

    if seen_ids:
        placeholders = ",".join("?" for _ in seen_ids)
        ledger.connection.execute(
            f"UPDATE files SET status='missing' WHERE root_id=? AND status='active' AND file_id NOT IN ({placeholders})",
            (root_id, *sorted(seen_ids)),
        )
    else:
        ledger.connection.execute(
            "UPDATE files SET status='missing' WHERE root_id=? AND status='active'", (root_id,)
        )
    completed = utc_now()
    ledger.connection.execute(
        "UPDATE scans SET completed_at=?, state='completed', discovered_count=?, hashed_count=?, error_count=? WHERE scan_id=?",
        (completed, discovered, hashed, len(errors), scan_id),
    )
    ledger.connection.execute("UPDATE roots SET last_scan_at=? WHERE root_id=?", (completed, root_id))
    ledger.connection.commit()
    return {
        "schema_version": 1,
        "scan_id": scan_id,
        "root_id": root_id,
        "root": str(root_path),
        "discovered_count": discovered,
        "hashed_count": hashed,
        "error_count": len(errors),
        "errors": errors[:25],
    }


def hash_files(ledger: Ledger, *, root_id: str | None = None, limit: int | None = None) -> dict[str, Any]:
    params: list[Any] = []
    where = "status='active' AND content_sha256 IS NULL"
    if root_id:
        where += " AND root_id=?"
        params.append(root_id)
    sql = f"SELECT * FROM files WHERE {where} ORDER BY relative_path"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    rows = ledger.connection.execute(sql, params).fetchall()
    completed = 0
    errors: list[dict[str, str]] = []
    for row in rows:
        root = ledger.connection.execute("SELECT path FROM roots WHERE root_id=?", (row["root_id"],)).fetchone()
        absolute = Path(root["path"]) / row["relative_path"]
        try:
            stat = absolute.stat()
            if stat.st_size != row["byte_size"] or stat.st_mtime_ns != row["mtime_ns"]:
                raise RuntimeError("file changed since scan; rescan before hashing")
            digest = sha256_file(absolute)
            ledger.connection.execute(
                "INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at) VALUES(?, ?, ?)",
                (digest, stat.st_size, utc_now()),
            )
            ledger.connection.execute("UPDATE files SET content_sha256=? WHERE file_id=?", (digest, row["file_id"]))
            completed += 1
        except (OSError, RuntimeError) as exc:
            errors.append({"file_id": row["file_id"], "path": str(absolute), "error": str(exc)})
    ledger.connection.commit()
    return {"hashed_count": completed, "error_count": len(errors), "errors": errors[:25]}


def exact_duplicate_groups(
    ledger: Ledger, *, root_id: str | None = None, limit: int = 100
) -> dict[str, Any]:
    params: list[Any] = []
    where = "f.status='active' AND f.content_sha256 IS NOT NULL"
    if root_id:
        where += " AND f.root_id=?"
        params.append(root_id)
    group_rows = ledger.connection.execute(
        f"""
        SELECT f.content_sha256, COUNT(*) AS item_count, MAX(f.byte_size) AS byte_size
        FROM files f WHERE {where}
        GROUP BY f.content_sha256 HAVING COUNT(*) > 1
        ORDER BY (COUNT(*) - 1) * MAX(f.byte_size) DESC
        LIMIT ?
        """,
        (*params, max(1, min(limit, 500))),
    ).fetchall()
    groups: list[dict[str, Any]] = []
    for group in group_rows:
        item_params: list[Any] = [group["content_sha256"]]
        item_sql = """
            SELECT f.file_id, f.relative_path, f.byte_size, r.path AS root_path
            FROM files f JOIN roots r ON r.root_id=f.root_id
            WHERE f.content_sha256=? AND f.status='active'
        """
        if root_id:
            item_sql += " AND f.root_id=?"
            item_params.append(root_id)
        item_sql += " ORDER BY r.path, f.relative_path"
        items = [
            {
                "file_id": row["file_id"],
                "relative_path": row["relative_path"],
                "absolute_path": str(Path(row["root_path"]) / row["relative_path"]),
            }
            for row in ledger.connection.execute(item_sql, item_params).fetchall()
        ]
        groups.append(
            {
                "sha256": group["content_sha256"],
                "item_count": group["item_count"],
                "byte_size": group["byte_size"],
                "potential_redundant_bytes": (group["item_count"] - 1) * group["byte_size"],
                "items": items,
            }
        )
    return {
        "group_count": len(groups),
        "potential_redundant_bytes": sum(group["potential_redundant_bytes"] for group in groups),
        "groups": groups,
    }
