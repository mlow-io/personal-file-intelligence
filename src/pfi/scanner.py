from __future__ import annotations

import collections
import fnmatch
import os
import stat as stat_module
import uuid
import json
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import Ledger
from .util import canonical_json, fast_probe_hash, mime_for, normalized_path, sha256_file, utc_now


DEFAULT_IGNORED = {
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".DS_Store",
    "DerivedData",
    "target",
    "dist",
    "build",
}


def _load_ignore_patterns(root_path: Path) -> list[str]:
    patterns: list[str] = []
    for filename in [".pfiignore", ".gitignore"]:
        p = root_path / filename
        if p.is_file():
            try:
                for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        patterns.append(line.rstrip("/"))
            except OSError:
                pass
    return patterns


def _is_ignored(name: str, rel_path: str, patterns: list[str]) -> bool:
    if name in DEFAULT_IGNORED:
        return True
    for pat in patterns:
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat):
            return True
        if "/" not in pat and fnmatch.fnmatch(name, pat):
            return True
    return False


HYDRATION_POLICIES = {"local_only", "allow_download", "require_approval"}
_ERROR_DETAIL_LIMIT = 100


class StaleInputError(RuntimeError):
    """The file identity changed while content was being read."""


class _ScanCancelled(RuntimeError):
    pass


def register_root(
    ledger: Ledger, path: str | Path, *, allow_nested: bool = False
) -> dict[str, Any]:
    root = normalized_path(path)
    if not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")
    rows = ledger.connection.execute("SELECT * FROM roots").fetchall()
    for row in rows:
        existing_path = normalized_path(row["path"], strict=False)
        if root == existing_path:
            return dict(row)
        if root.is_relative_to(existing_path):
            if not allow_nested:
                raise ValueError(
                    f"Cannot register nested root '{root}': already covered by parent root '{existing_path}'"
                )
        if existing_path.is_relative_to(root):
            raise ValueError(
                f"Cannot register parent root '{root}': encloses existing child root '{existing_path}'"
            )

    root_id = str(uuid.uuid4())
    now = utc_now()
    ledger.connection.execute(
        "INSERT INTO roots(root_id, path, display_name, created_at) VALUES(?, ?, ?, ?)",
        (root_id, str(root), root.name or str(root), now),
    )
    ledger.connection.commit()
    return dict(
        ledger.connection.execute("SELECT * FROM roots WHERE root_id=?", (root_id,)).fetchone()
    )


def resolve_canonical_root(ledger: Ledger, file_path: str | Path) -> tuple[str, str] | None:
    canonical = normalized_path(file_path, strict=False)
    rows = ledger.connection.execute("SELECT root_id, path FROM roots").fetchall()
    matches: list[tuple[int, str, str]] = []
    for row in rows:
        r_path = normalized_path(row["path"], strict=False)
        if canonical == r_path:
            matches.append((len(r_path.parts), row["root_id"], "."))
        elif canonical.is_relative_to(r_path):
            rel = str(canonical.relative_to(r_path))
            matches.append((len(r_path.parts), row["root_id"], rel))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return (matches[0][1], matches[0][2])


def _existing_for_path(ledger: Ledger, root_id: str, relative_path: str):
    return ledger.connection.execute(
        "SELECT * FROM files WHERE root_id = ? AND relative_path = ?",
        (root_id, relative_path),
    ).fetchone()


def _rename_candidate(ledger: Ledger, root_path: Path, root_id: str, file_stat: os.stat_result):
    rows = ledger.connection.execute(
        "SELECT * FROM files WHERE root_id = ? AND device = ? AND inode = ? AND status = 'active'",
        (root_id, file_stat.st_dev, file_stat.st_ino),
    ).fetchall()
    missing = [row for row in rows if not (root_path / row["relative_path"]).exists()]
    return missing[0] if len(missing) == 1 else None


def _catalog_fingerprint(file_stat: os.stat_result) -> tuple[int, int, int, int]:
    return (
        int(file_stat.st_dev),
        int(file_stat.st_ino),
        int(file_stat.st_size),
        int(file_stat.st_mtime_ns),
    )


def _read_fingerprint(file_stat: os.stat_result) -> tuple[int, int, int, int, int]:
    return (*_catalog_fingerprint(file_stat), int(file_stat.st_ctime_ns))


def _matches_catalog(file_stat: os.stat_result, row: Any) -> bool:
    return _catalog_fingerprint(file_stat) == (
        int(row["device"]),
        int(row["inode"]),
        int(row["byte_size"]),
        int(row["mtime_ns"]),
    )


def _stable_sha256(
    path: Path, *, expected_stat: os.stat_result | None = None
) -> tuple[str, os.stat_result]:
    before = path.stat(follow_symlinks=False)
    if not stat_module.S_ISREG(before.st_mode):
        raise StaleInputError("path is no longer a regular file")
    if expected_stat is not None and _read_fingerprint(before) != _read_fingerprint(expected_stat):
        raise StaleInputError("file changed before content read")
    digest = sha256_file(path)
    after = path.stat(follow_symlinks=False)
    if _read_fingerprint(before) != _read_fingerprint(after):
        raise StaleInputError("file changed during content read")
    return digest, after


def _materialization_state(path: Path, file_stat: os.stat_result) -> str:
    offline_flag = getattr(stat_module, "UF_OFFLINE", 0)
    file_flags = getattr(file_stat, "st_flags", 0)
    if offline_flag and file_flags & offline_flag:
        return "placeholder"
    if path.suffix.casefold() == ".icloud":
        return "placeholder"
    return "local"


def _validate_hydration_policy(value: str) -> str:
    if value not in HYDRATION_POLICIES:
        choices = ", ".join(sorted(HYDRATION_POLICIES))
        raise ValueError(f"hydration policy must be one of: {choices}")
    return value


def _lease_expiry(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def recover_expired_scans(ledger: Ledger, *, root_id: str | None = None) -> int:
    now = utc_now()
    params: list[Any] = [now]
    sql = """
        SELECT * FROM scans
        WHERE state='running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
    """
    if root_id:
        sql += " AND root_id=?"
        params.append(root_id)
    rows = ledger.connection.execute(sql, params).fetchall()
    if not rows:
        return 0
    with ledger.transaction() as connection:
        for row in rows:
            try:
                details = json.loads(row["errors_json"] or "[]")
            except json.JSONDecodeError:
                details = []
            if not isinstance(details, list):
                details = []
            _append_error(
                details,
                path=str(row["root_id"]),
                kind="expired_lease",
                error="scan worker lease expired; committed catalog checkpoints were retained",
            )
            connection.execute(
                """
                UPDATE scans SET state='failed', completed_at=?, enumeration_complete=0,
                    error_count=error_count + 1, errors_json=?, lease_owner=NULL,
                    lease_expires_at=NULL, heartbeat_at=?
                WHERE scan_id=? AND state='running'
                """,
                (now, canonical_json(details), now, row["scan_id"]),
            )
    return len(rows)


def _append_error(
    details: list[dict[str, str]], *, path: str, kind: str, error: BaseException | str
) -> dict[str, str] | None:
    if len(details) < _ERROR_DETAIL_LIMIT:
        value = {"path": path, "kind": kind, "error": str(error)}
        details.append(value)
        return value
    return None


def _finish_scan(
    ledger: Ledger,
    *,
    scan_id: str,
    root_id: str,
    state: str,
    enumeration_complete: bool,
    discovered: int,
    hashed: int,
    errors: list[dict[str, str]],
    error_count: int,
    skipped_hydration: int,
    stale_inputs: int,
    reused_hashes: int,
    audit_rehashes: int,
    last_relative_path: str | None,
) -> tuple[str, int]:
    completed = utc_now()
    missing_count = 0
    checkpoint = {
        "last_relative_path": last_relative_path,
        "discovered_count": discovered,
        "hashed_count": hashed,
        "terminal_state": state,
    }
    with ledger.transaction() as connection:
        if state == "complete" and enumeration_complete:
            cursor = connection.execute(
                """
                UPDATE files SET status='missing'
                WHERE root_id=? AND status='active'
                  AND (last_scan_id IS NULL OR last_scan_id<>?)
                """,
                (root_id, scan_id),
            )
            missing_count = max(0, cursor.rowcount)
        connection.execute(
            """
            UPDATE scans SET completed_at=?, state=?, discovered_count=?, hashed_count=?,
                error_count=?, enumeration_complete=?, missing_count=?,
                skipped_hydration_count=?, stale_input_count=?, reused_hash_count=?,
                audit_rehash_count=?, errors_json=?, checkpoint_json=?, lease_owner=NULL,
                lease_expires_at=NULL, heartbeat_at=?
            WHERE scan_id=?
            """,
            (
                completed,
                state,
                discovered,
                hashed,
                error_count,
                int(enumeration_complete),
                missing_count,
                skipped_hydration,
                stale_inputs,
                reused_hashes,
                audit_rehashes,
                canonical_json(errors),
                canonical_json(checkpoint),
                completed,
                scan_id,
            ),
        )
        connection.execute(
            """
            UPDATE roots SET last_scan_at=?,
                last_complete_scan_id=CASE WHEN ?='complete' THEN ? ELSE last_complete_scan_id END
            WHERE root_id=?
            """,
            (completed, state, scan_id, root_id),
        )
    return completed, missing_count


def _record_directory(
    ledger: Ledger,
    root_id: str,
    root_path: Path,
    dir_path: Path | str,
    seen_at: str,
) -> str:
    path_obj = Path(dir_path)
    try:
        rel = path_obj.relative_to(root_path)
    except ValueError:
        return ""
    rel_str = "" if rel == Path(".") else rel.as_posix()
    name = (root_path.name or root_id) if rel_str == "" else rel.name
    depth = 0 if rel_str == "" else len(rel.parts)

    parent_dir_id = None
    if rel_str != "":
        parent_rel = "" if rel.parent == Path(".") else rel.parent.as_posix()
        p_row = ledger.connection.execute(
            "SELECT dir_id FROM directories WHERE root_id=? AND relative_path=?",
            (root_id, parent_rel),
        ).fetchone()
        if p_row:
            parent_dir_id = p_row["dir_id"]
        else:
            parent_dir_id = _record_directory(
                ledger, root_id, root_path, root_path / parent_rel, seen_at
            )

    existing = ledger.connection.execute(
        "SELECT dir_id FROM directories WHERE root_id=? AND relative_path=?",
        (root_id, rel_str),
    ).fetchone()
    dir_id = existing["dir_id"] if existing else str(uuid.uuid4())

    ledger.connection.execute(
        """
        INSERT INTO directories(
            dir_id, root_id, parent_dir_id, relative_path, name, depth, last_seen_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(root_id, relative_path) DO UPDATE SET
            parent_dir_id=excluded.parent_dir_id,
            name=excluded.name,
            depth=excluded.depth,
            last_seen_at=excluded.last_seen_at
        """,
        (dir_id, root_id, parent_dir_id, rel_str, name, depth, seen_at),
    )
    return dir_id


def _prune_unseen_directories(ledger: Ledger, root_id: str, started: str) -> None:
    stale = ledger.connection.execute(
        "SELECT dir_id FROM directories WHERE root_id=? AND last_seen_at < ? ORDER BY depth DESC",
        (root_id, started),
    ).fetchall()
    for row in stale:
        ledger.connection.execute("DELETE FROM directories WHERE dir_id=?", (row["dir_id"],))
    ledger.connection.commit()


def update_directory_rollups(ledger: Ledger, root_id: str) -> None:
    direct_counts: dict[str, int] = collections.defaultdict(int)
    direct_bytes: dict[str, int] = collections.defaultdict(int)
    for row in ledger.connection.execute(
        "SELECT relative_path, byte_size FROM files WHERE root_id=? AND status='active'",
        (root_id,),
    ):
        rel_p = Path(row["relative_path"]).parent
        dir_rel = "" if rel_p == Path(".") else rel_p.as_posix()
        direct_counts[dir_rel] += 1
        direct_bytes[dir_rel] += int(row["byte_size"] or 0)

    dirs = ledger.connection.execute(
        "SELECT dir_id, parent_dir_id, relative_path, depth FROM directories WHERE root_id=? ORDER BY depth DESC",
        (root_id,),
    ).fetchall()

    id_to_rel = {row["dir_id"]: row["relative_path"] for row in dirs}
    rollup_counts = dict(direct_counts)
    rollup_bytes = dict(direct_bytes)

    for row in dirs:
        rel = row["relative_path"]
        p_id = row["parent_dir_id"]
        if p_id and p_id in id_to_rel:
            p_rel = id_to_rel[p_id]
            rollup_counts[p_rel] = rollup_counts.get(p_rel, 0) + rollup_counts.get(rel, 0)
            rollup_bytes[p_rel] = rollup_bytes.get(p_rel, 0) + rollup_bytes.get(rel, 0)

    updates = [
        (
            rollup_counts.get(row["relative_path"], 0),
            rollup_bytes.get(row["relative_path"], 0),
            row["dir_id"],
        )
        for row in dirs
    ]
    if updates:
        ledger.connection.executemany(
            "UPDATE directories SET cached_file_count=?, cached_byte_size=? WHERE dir_id=?",
            updates,
        )
        ledger.connection.commit()


def scan_root(
    ledger: Ledger,
    path: str | Path,
    *,
    allow_nested: bool = False,
    hash_all: bool = False,
    include_hidden: bool = False,
    hydration_policy: str = "local_only",
    audit_rehash_limit: int = 0,
    batch_size: int = 250,
    cancel_check: Callable[[], bool] | None = None,
    on_checkpoint: Callable[[dict[str, Any]], None] | None = None,
    worker_id: str | None = None,
    lease_seconds: int = 300,
    scan_id: str | None = None,
) -> dict[str, Any]:
    hydration_policy = _validate_hydration_policy(hydration_policy)
    if audit_rehash_limit < 0:
        raise ValueError("audit_rehash_limit must be non-negative")
    if batch_size < 1 or batch_size > 5000:
        raise ValueError("batch_size must be between 1 and 5000")
    if lease_seconds < 1 or lease_seconds > 86_400:
        raise ValueError("lease_seconds must be between 1 and 86400")

    root_record = register_root(ledger, path, allow_nested=allow_nested)
    root_path = Path(root_record["path"])
    root_id = root_record["root_id"]
    recover_expired_scans(ledger, root_id=root_id)
    active_scan = ledger.connection.execute(
        "SELECT scan_id, lease_owner, lease_expires_at FROM scans WHERE root_id=? AND state='running'",
        (root_id,),
    ).fetchone()
    if active_scan is not None:
        raise ValueError(
            f"root already has running scan {active_scan['scan_id']} leased to "
            f"{active_scan['lease_owner'] or 'unknown'} until {active_scan['lease_expires_at'] or 'unknown'}"
        )
    scan_id = scan_id or str(uuid.uuid4())
    if ledger.connection.execute(
        "SELECT 1 FROM scans WHERE scan_id=?", (scan_id,)
    ).fetchone() is not None:
        raise ValueError(f"scan_id already exists: {scan_id}")
    started = utc_now()
    worker_id = worker_id or f"scan:{os.getpid()}"
    lease_expires_at = _lease_expiry(lease_seconds)
    ledger.connection.execute(
        """
        INSERT INTO scans(
            scan_id, root_id, started_at, state, hydration_policy, include_hidden,
            checkpoint_json, errors_json, lease_owner, lease_expires_at, heartbeat_at
        ) VALUES(?, ?, ?, 'running', ?, ?, '{}', '[]', ?, ?, ?)
        """,
        (
            scan_id,
            root_id,
            started,
            hydration_policy,
            int(include_hidden),
            worker_id,
            lease_expires_at,
            started,
        ),
    )
    ledger.connection.commit()

    discovered = 0
    hashed = 0
    error_count = 0
    skipped_hydration = 0
    stale_inputs = 0
    reused_hashes = 0
    audit_rehashes = 0
    errors: list[dict[str, str]] = []
    traversal_incomplete = False
    last_relative_path: str | None = None
    checkpoint_file_ids: list[str] = []

    def record_error(path_value: str, kind: str, error: BaseException | str) -> None:
        nonlocal error_count
        error_count += 1
        _append_error(errors, path=path_value, kind=kind, error=error)

    def walk_error(error: OSError) -> None:
        nonlocal traversal_incomplete
        traversal_incomplete = True
        record_error(getattr(error, "filename", None) or str(root_path), "enumeration", error)

    def checkpoint() -> None:
        nonlocal checkpoint_file_ids
        ledger.connection.execute(
            """
            UPDATE scans SET discovered_count=?, hashed_count=?, error_count=?,
                skipped_hydration_count=?, stale_input_count=?, reused_hash_count=?,
                audit_rehash_count=?, errors_json=?, checkpoint_json=?,
                lease_expires_at=?, heartbeat_at=?
            WHERE scan_id=?
            """,
            (
                discovered,
                hashed,
                error_count,
                skipped_hydration,
                stale_inputs,
                reused_hashes,
                audit_rehashes,
                canonical_json(errors),
                canonical_json(
                    {
                        "last_relative_path": last_relative_path,
                        "discovered_count": discovered,
                        "hashed_count": hashed,
                    }
                ),
                _lease_expiry(lease_seconds),
                utc_now(),
                scan_id,
            ),
        )
        ledger.connection.commit()
        if on_checkpoint is not None:
            on_checkpoint({
                "scan_id": scan_id,
                "root_id": root_id,
                "discovered_count": discovered,
                "hashed_count": hashed,
                "last_relative_path": last_relative_path,
                "file_ids": list(checkpoint_file_ids),
                # A checkpoint is an observation of committed work, never a
                # claim that traversal is complete or disappearance-safe.
                "enumeration_complete": False,
            })
        checkpoint_file_ids = []

    ignore_patterns = _load_ignore_patterns(root_path)

    try:
        for directory, dirnames, filenames in os.walk(
            root_path, followlinks=False, onerror=walk_error
        ):
            if cancel_check and cancel_check():
                raise _ScanCancelled("scan cancellation requested")

            filtered_dirnames = []
            for dname in dirnames:
                if not include_hidden and dname.startswith("."):
                    continue
                d_rel = (
                    dname
                    if Path(directory) == root_path
                    else f"{Path(directory).relative_to(root_path).as_posix()}/{dname}"
                )
                if _is_ignored(dname, d_rel, ignore_patterns):
                    continue
                filtered_dirnames.append(dname)
            dirnames[:] = filtered_dirnames

            filtered_filenames = []
            for fname in filenames:
                if not include_hidden and fname.startswith("."):
                    continue
                f_rel = (
                    fname
                    if Path(directory) == root_path
                    else f"{Path(directory).relative_to(root_path).as_posix()}/{fname}"
                )
                if _is_ignored(fname, f_rel, ignore_patterns):
                    continue
                filtered_filenames.append(fname)
            filenames = filtered_filenames

            _record_directory(ledger, root_id, root_path, directory, started)
            for filename in filenames:
                if cancel_check and cancel_check():
                    raise _ScanCancelled("scan cancellation requested")
                absolute = Path(directory) / filename
                try:
                    file_stat = absolute.stat(follow_symlinks=False)
                    if not stat_module.S_ISREG(file_stat.st_mode):
                        continue
                    relative = str(absolute.relative_to(root_path))
                except (OSError, ValueError) as exc:
                    traversal_incomplete = True
                    record_error(str(absolute), "catalog", exc)
                    continue

                other_root_file = ledger.connection.execute(
                    "SELECT root_id, relative_path FROM files WHERE device = ? AND inode = ? AND root_id <> ? AND status = 'active'",
                    (int(file_stat.st_dev), int(file_stat.st_ino), root_id),
                ).fetchone()
                if other_root_file is not None:
                    raise ValueError(
                        f"Catalog integrity violation: file '{relative}' already cataloged under root '{other_root_file['root_id']}' at '{other_root_file['relative_path']}'"
                    )

                existing = _existing_for_path(ledger, root_id, relative)
                if existing is None:
                    existing = _rename_candidate(ledger, root_path, root_id, file_stat)
                file_id = existing["file_id"] if existing else str(uuid.uuid4())
                previous_hash = existing["content_sha256"] if existing else None
                unchanged = bool(existing and _matches_catalog(file_stat, existing))
                content_hash = previous_hash if unchanged else None
                materialization = _materialization_state(absolute, file_stat)
                checked_at = utc_now()
                should_audit = bool(
                    hash_all
                    and content_hash
                    and audit_rehashes < audit_rehash_limit
                )

                if hash_all and content_hash and not should_audit:
                    reused_hashes += 1
                if hash_all and (content_hash is None or should_audit):
                    if materialization == "placeholder" and hydration_policy != "allow_download":
                        skipped_hydration += 1
                    else:
                        was_audit = bool(content_hash and should_audit)
                        try:
                            if file_stat.st_size <= 128 * 1024 or should_audit:
                                digest, stable_stat = _stable_sha256(
                                    absolute, expected_stat=file_stat
                                )
                                file_stat = stable_stat
                                materialization = _materialization_state(absolute, file_stat)
                                if was_audit:
                                    audit_rehashes += 1
                                else:
                                    hashed += 1
                                content_hash = digest
                                ledger.connection.execute(
                                    """
                                    INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at)
                                    VALUES(?, ?, ?)
                                    """,
                                    (content_hash, file_stat.st_size, utc_now()),
                                )
                            else:
                                p_digest = fast_probe_hash(absolute, file_size=file_stat.st_size)
                                probe_key = f"probe:{p_digest}"
                                # A probe digest is a heuristic key, not verified
                                # content identity: any other active file holding
                                # the same key anywhere in the ledger (any root,
                                # including one already holding the verified full
                                # digest) forces full verification before this
                                # value may persist.
                                collision = ledger.connection.execute(
                                    """
                                    SELECT file_id, root_id, relative_path, content_sha256 FROM files
                                    WHERE status='active' AND (content_sha256=? OR content_sha256=?)
                                    """,
                                    (probe_key, p_digest),
                                ).fetchone()
                                if collision is None:
                                    content_hash = probe_key
                                    hashed += 1
                                    ledger.connection.execute(
                                        """
                                        INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at)
                                        VALUES(?, ?, ?)
                                        """,
                                        (content_hash, file_stat.st_size, utc_now()),
                                    )
                                else:
                                    digest, stable_stat = _stable_sha256(
                                        absolute, expected_stat=file_stat
                                    )
                                    file_stat = stable_stat
                                    materialization = _materialization_state(absolute, file_stat)
                                    content_hash = digest
                                    hashed += 1
                                    ledger.connection.execute(
                                        """
                                        INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at)
                                        VALUES(?, ?, ?)
                                        """,
                                        (content_hash, file_stat.st_size, utc_now()),
                                    )
                                    other_hash = collision["content_sha256"]
                                    if other_hash and other_hash.startswith("probe:") and collision["file_id"] != file_id:
                                        other_root = ledger.connection.execute(
                                            "SELECT path FROM roots WHERE root_id=?",
                                            (collision["root_id"],),
                                        ).fetchone()
                                        if other_root is not None:
                                            other_abs = Path(other_root["path"]) / collision["relative_path"]
                                            try:
                                                other_digest, other_stat = _stable_sha256(other_abs)
                                                ledger.connection.execute(
                                                    """
                                                    INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at)
                                                    VALUES(?, ?, ?)
                                                    """,
                                                    (other_digest, other_stat.st_size, utc_now()),
                                                )
                                                ledger.connection.execute(
                                                    "UPDATE files SET content_sha256=? WHERE file_id=?",
                                                    (other_digest, collision["file_id"]),
                                                )
                                            except OSError:
                                                pass
                        except StaleInputError as exc:
                            stale_inputs += 1
                            record_error(str(absolute), "stale_input", exc)
                            try:
                                latest_stat = absolute.stat(follow_symlinks=False)
                                if stat_module.S_ISREG(latest_stat.st_mode):
                                    file_stat = latest_stat
                                    materialization = _materialization_state(absolute, latest_stat)
                                    content_hash = (
                                        previous_hash
                                        if existing and _matches_catalog(latest_stat, existing)
                                        else None
                                    )
                            except OSError as refresh_error:
                                traversal_incomplete = True
                                record_error(str(absolute), "catalog_refresh", refresh_error)
                                continue
                        except OSError as exc:
                            record_error(str(absolute), "content_read", exc)

                now = utc_now()
                values = (
                    file_id,
                    root_id,
                    relative,
                    file_stat.st_dev,
                    file_stat.st_ino,
                    file_stat.st_size,
                    file_stat.st_mtime_ns,
                    file_stat.st_ctime_ns,
                    mime_for(absolute),
                    absolute.suffix.lower(),
                    content_hash,
                    "active",
                    existing["first_seen_at"] if existing else now,
                    now,
                    scan_id,
                    materialization,
                    checked_at,
                )
                if existing:
                    ledger.connection.execute(
                        """
                        UPDATE files SET root_id=?, relative_path=?, device=?, inode=?, byte_size=?,
                            mtime_ns=?, ctime_ns=?, mime_type=?, extension=?, content_sha256=?,
                            status=?, first_seen_at=?, last_seen_at=?, last_scan_id=?,
                            materialization_state=?, materialization_checked_at=?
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
                            status, first_seen_at, last_seen_at, last_scan_id,
                            materialization_state, materialization_checked_at
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        values,
                    )
                if existing is None or existing["relative_path"] != relative:
                    ledger.refresh_fts(file_id, absolute.name, relative)
                last_relative_path = relative
                checkpoint_file_ids.append(file_id)
                discovered += 1
                if discovered % batch_size == 0:
                    checkpoint()

        checkpoint()
        state = "partial" if traversal_incomplete else "complete"
        enumeration_complete = not traversal_incomplete
        if enumeration_complete:
            _prune_unseen_directories(ledger, root_id, started)
        completed, missing_count = _finish_scan(
            ledger,
            scan_id=scan_id,
            root_id=root_id,
            state=state,
            enumeration_complete=enumeration_complete,
            discovered=discovered,
            hashed=hashed,
            errors=errors,
            error_count=error_count,
            skipped_hydration=skipped_hydration,
            stale_inputs=stale_inputs,
            reused_hashes=reused_hashes,
            audit_rehashes=audit_rehashes,
            last_relative_path=last_relative_path,
        )
        update_directory_rollups(ledger, root_id)
    except _ScanCancelled:
        ledger.connection.rollback()
        state = "cancelled"
        enumeration_complete = False
        completed, missing_count = _finish_scan(
            ledger,
            scan_id=scan_id,
            root_id=root_id,
            state=state,
            enumeration_complete=False,
            discovered=discovered,
            hashed=hashed,
            errors=errors,
            error_count=error_count,
            skipped_hydration=skipped_hydration,
            stale_inputs=stale_inputs,
            reused_hashes=reused_hashes,
            audit_rehashes=audit_rehashes,
            last_relative_path=last_relative_path,
        )
    except KeyboardInterrupt:
        ledger.connection.rollback()
        _finish_scan(
            ledger,
            scan_id=scan_id,
            root_id=root_id,
            state="cancelled",
            enumeration_complete=False,
            discovered=discovered,
            hashed=hashed,
            errors=errors,
            error_count=error_count,
            skipped_hydration=skipped_hydration,
            stale_inputs=stale_inputs,
            reused_hashes=reused_hashes,
            audit_rehashes=audit_rehashes,
            last_relative_path=last_relative_path,
        )
        raise
    except Exception as exc:
        ledger.connection.rollback()
        record_error(str(root_path), "fatal", exc)
        _finish_scan(
            ledger,
            scan_id=scan_id,
            root_id=root_id,
            state="failed",
            enumeration_complete=False,
            discovered=discovered,
            hashed=hashed,
            errors=errors,
            error_count=error_count,
            skipped_hydration=skipped_hydration,
            stale_inputs=stale_inputs,
            reused_hashes=reused_hashes,
            audit_rehashes=audit_rehashes,
            last_relative_path=last_relative_path,
        )
        raise

    return {
        "schema_version": 2,
        "scan_id": scan_id,
        "root_id": root_id,
        "root": str(root_path),
        "state": state,
        "enumeration_complete": enumeration_complete,
        "started_at": started,
        "completed_at": completed,
        "hydration_policy": hydration_policy,
        "discovered_count": discovered,
        "hashed_count": hashed,
        "reused_hash_count": reused_hashes,
        "audit_rehash_count": audit_rehashes,
        "skipped_hydration_count": skipped_hydration,
        "stale_input_count": stale_inputs,
        "missing_count": missing_count,
        "error_count": error_count,
        "errors": errors[:25],
    }


def _paged_file_rows(
    ledger: Ledger,
    *,
    predicate: str,
    root_id: str | None,
    page_size: int,
    limit: int | None,
) -> Iterator[Any]:
    last_file_id = ""
    yielded = 0
    while limit is None or yielded < limit:
        batch_limit = page_size if limit is None else min(page_size, limit - yielded)
        params: list[Any] = [last_file_id]
        root_predicate = ""
        if root_id:
            root_predicate = " AND f.root_id=?"
            params.append(root_id)
        params.append(batch_limit)
        rows = ledger.connection.execute(
            f"""
            SELECT f.*, r.path AS root_path
            FROM files f JOIN roots r ON r.root_id=f.root_id
            WHERE f.status='active' AND ({predicate}) AND f.file_id>? {root_predicate}
            ORDER BY f.file_id
            LIMIT ?
            """,
            params,
        ).fetchall()
        if not rows:
            break
        for row in rows:
            yield row
            yielded += 1
        last_file_id = rows[-1]["file_id"]


def _persist_hash(
    ledger: Ledger, row: Any, digest: str, file_stat: os.stat_result, materialization: str
) -> None:
    with ledger.transaction() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO content_objects(sha256, byte_size, first_seen_at)
            VALUES(?, ?, ?)
            """,
            (digest, file_stat.st_size, utc_now()),
        )
        cursor = connection.execute(
            """
            UPDATE files SET content_sha256=?, materialization_state=?,
                materialization_checked_at=?
            WHERE file_id=? AND status='active' AND device=? AND inode=?
              AND byte_size=? AND mtime_ns=?
            """,
            (
                digest,
                materialization,
                utc_now(),
                row["file_id"],
                row["device"],
                row["inode"],
                row["byte_size"],
                row["mtime_ns"],
            ),
        )
        if cursor.rowcount != 1:
            raise StaleInputError("catalog identity changed before hash commit")


def hash_files(
    ledger: Ledger,
    *,
    root_id: str | None = None,
    file_ids: Sequence[str] | None = None,
    limit: int | None = None,
    page_size: int = 250,
    hydration_policy: str = "local_only",
    audit_rehash_limit: int = 0,
) -> dict[str, Any]:
    hydration_policy = _validate_hydration_policy(hydration_policy)
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")
    if page_size < 1 or page_size > 5000:
        raise ValueError("page_size must be between 1 and 5000")
    if audit_rehash_limit < 0:
        raise ValueError("audit_rehash_limit must be non-negative")
    if file_ids is not None and audit_rehash_limit:
        raise ValueError("targeted hashing does not support audit rehash")

    hashed = 0
    audited = 0
    changed_hashes = 0
    skipped_hydration = 0
    stale_inputs = 0
    error_count = 0
    errors: list[dict[str, str]] = []

    def record(row: Any, kind: str, error: BaseException | str) -> None:
        nonlocal error_count
        error_count += 1
        detail = _append_error(
            errors,
            path=str(Path(row["root_path"]) / row["relative_path"]),
            kind=kind,
            error=error,
        )
        if detail is not None:
            detail["file_id"] = row["file_id"]

    def process(row: Any, *, audit: bool) -> None:
        nonlocal hashed, audited, changed_hashes, skipped_hydration, stale_inputs
        absolute = Path(row["root_path"]) / row["relative_path"]
        try:
            file_stat = absolute.stat(follow_symlinks=False)
            if not stat_module.S_ISREG(file_stat.st_mode) or not _matches_catalog(file_stat, row):
                raise StaleInputError("file changed since scan; rescan before hashing")
            materialization = _materialization_state(absolute, file_stat)
            if materialization == "placeholder" and hydration_policy != "allow_download":
                with ledger.transaction() as connection:
                    connection.execute(
                        """
                        UPDATE files SET materialization_state=?, materialization_checked_at=?
                        WHERE file_id=?
                        """,
                        (materialization, utc_now(), row["file_id"]),
                    )
                skipped_hydration += 1
                return
            digest, stable_stat = _stable_sha256(absolute, expected_stat=file_stat)
            materialization = _materialization_state(absolute, stable_stat)
            _persist_hash(ledger, row, digest, stable_stat, materialization)
            if audit:
                audited += 1
                if digest != row["content_sha256"]:
                    changed_hashes += 1
            else:
                hashed += 1
        except StaleInputError as exc:
            stale_inputs += 1
            record(row, "stale_input", exc)
        except OSError as exc:
            record(row, "content_read", exc)

    if audit_rehash_limit:
        for row in _paged_file_rows(
            ledger,
            predicate="f.content_sha256 IS NOT NULL AND f.content_sha256 NOT LIKE 'probe:%'",
            root_id=root_id,
            page_size=page_size,
            limit=audit_rehash_limit,
        ):
            process(row, audit=True)

    if file_ids is not None:
        target_ids = list(dict.fromkeys(file_ids))
        if limit is not None:
            target_ids = target_ids[:limit]
        for file_id in target_ids:
            params: list[Any] = [file_id]
            root_predicate = ""
            if root_id:
                root_predicate = " AND f.root_id=?"
                params.append(root_id)
            row = ledger.connection.execute(
                f"""
                SELECT f.*, r.path AS root_path
                FROM files f JOIN roots r ON r.root_id=f.root_id
                WHERE f.file_id=? AND f.status='active' AND (f.content_sha256 IS NULL OR f.content_sha256 LIKE 'probe:%'){root_predicate}
                """,
                params,
            ).fetchone()
            if row is not None:
                process(row, audit=False)
    else:
        for row in _paged_file_rows(
            ledger,
            predicate="f.content_sha256 IS NULL OR f.content_sha256 LIKE 'probe:%'",
            root_id=root_id,
            page_size=page_size,
            limit=limit,
        ):
            process(row, audit=False)

    return {
        "schema_version": 2,
        "hydration_policy": hydration_policy,
        "hashed_count": hashed,
        "audited_count": audited,
        "changed_hash_count": changed_hashes,
        "skipped_hydration_count": skipped_hydration,
        "stale_input_count": stale_inputs,
        "error_count": error_count,
        "errors": errors[:25],
    }


def exact_duplicate_groups(
    ledger: Ledger, *, root_id: str | None = None, limit: int = 100
) -> dict[str, Any]:
    params: list[Any] = []
    where = (
        "f.status='active' AND f.content_sha256 IS NOT NULL "
        "AND f.content_sha256 NOT LIKE 'probe:%'"
    )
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
                "potential_redundant_bytes": (group["item_count"] - 1)
                * group["byte_size"],
                "items": items,
            }
        )
    return {
        "group_count": len(groups),
        "potential_redundant_bytes": sum(
            group["potential_redundant_bytes"] for group in groups
        ),
        "groups": groups,
    }
