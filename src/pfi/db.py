from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .migrations import LATEST_SCHEMA_VERSION, MIGRATIONS
from .util import utc_now


BASE_SCHEMA_VERSION = 1
SCHEMA_VERSION = LATEST_SCHEMA_VERSION

BASE_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roots (
    root_id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_scan_at TEXT
);

CREATE TABLE IF NOT EXISTS scans (
    scan_id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES roots(root_id),
    started_at TEXT NOT NULL,
    completed_at TEXT,
    state TEXT NOT NULL,
    discovered_count INTEGER NOT NULL DEFAULT 0,
    hashed_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS content_objects (
    sha256 TEXT PRIMARY KEY,
    byte_size INTEGER NOT NULL,
    first_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    file_id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES roots(root_id),
    relative_path TEXT NOT NULL,
    device INTEGER NOT NULL,
    inode INTEGER NOT NULL,
    byte_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    ctime_ns INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    extension TEXT NOT NULL,
    content_sha256 TEXT REFERENCES content_objects(sha256),
    status TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_scan_id TEXT REFERENCES scans(scan_id),
    UNIQUE(root_id, relative_path)
);
CREATE INDEX IF NOT EXISTS idx_files_root_status ON files(root_id, status);
CREATE INDEX IF NOT EXISTS idx_files_identity ON files(root_id, device, inode);
CREATE INDEX IF NOT EXISTS idx_files_content ON files(content_sha256);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES files(file_id),
    content_sha256 TEXT,
    kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    confidence REAL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(file_id, kind, provider, model, version, config_hash, input_hash)
);
CREATE INDEX IF NOT EXISTS idx_artifacts_file_kind ON artifacts(file_id, kind);

CREATE TABLE IF NOT EXISTS vectors (
    file_id TEXT NOT NULL REFERENCES files(file_id),
    kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    version TEXT NOT NULL,
    dims INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(file_id, kind, provider, model, version)
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT,
    state TEXT NOT NULL,
    request_json TEXT NOT NULL,
    total_items INTEGER NOT NULL DEFAULT 0,
    completed_items INTEGER NOT NULL DEFAULT 0,
    failed_items INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS selections (
    selection_id TEXT PRIMARY KEY,
    root_id TEXT REFERENCES roots(root_id),
    query_json TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    item_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS selection_items (
    selection_id TEXT NOT NULL REFERENCES selections(selection_id),
    ordinal INTEGER NOT NULL,
    file_id TEXT NOT NULL REFERENCES files(file_id),
    relative_path TEXT NOT NULL,
    device INTEGER NOT NULL,
    inode INTEGER NOT NULL,
    byte_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    PRIMARY KEY(selection_id, file_id)
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    selection_id TEXT NOT NULL REFERENCES selections(selection_id),
    summary TEXT NOT NULL,
    plan_hash TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL REFERENCES proposals(proposal_id),
    plan_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS operations (
    operation_id TEXT PRIMARY KEY,
    transaction_id TEXT NOT NULL REFERENCES transactions(transaction_id),
    ordinal INTEGER NOT NULL,
    file_id TEXT NOT NULL REFERENCES files(file_id),
    action TEXT NOT NULL,
    source_path TEXT NOT NULL,
    destination_path TEXT NOT NULL,
    expected_device INTEGER NOT NULL,
    expected_inode INTEGER NOT NULL,
    expected_size INTEGER NOT NULL,
    expected_mtime_ns INTEGER NOT NULL,
    state TEXT NOT NULL,
    error TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    subject_id TEXT,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    file_id UNINDEXED,
    name,
    path,
    text,
    tokenize='unicode61'
);
"""

# Kept as a compatibility alias for tests and external development scripts.
SCHEMA = BASE_SCHEMA


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA synchronous = FULL")
        self._initialize_and_migrate()

    def _initialize_and_migrate(self) -> None:
        meta_exists = self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        self.connection.executescript(BASE_SCHEMA)
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        if not meta_exists:
            self.connection.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(BASE_SCHEMA_VERSION),),
            )
            self.connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
                (BASE_SCHEMA_VERSION, "baseline schema", utc_now()),
            )
            self.connection.commit()

        row = self.connection.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
        current = int(row["value"]) if row else BASE_SCHEMA_VERSION
        if current >= BASE_SCHEMA_VERSION:
            self.connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
                (BASE_SCHEMA_VERSION, "baseline schema (observed)", utc_now()),
            )
            self.connection.commit()
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"ledger schema {current} is newer than this pfi build supports ({SCHEMA_VERSION})"
            )
        for migration in MIGRATIONS:
            if migration.version <= current:
                continue
            if migration.version != current + 1:
                raise RuntimeError(
                    f"non-contiguous migration: current={current}, next={migration.version}"
                )
            self.connection.executescript(migration.sql)
            self.connection.execute(
                "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
                (migration.version, migration.name, utc_now()),
            )
            self.connection.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(migration.version),),
            )
            self.connection.commit()
            current = migration.version

    @property
    def schema_version(self) -> int:
        row = self.connection.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()
        return int(row["value"])

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        if getattr(self.connection, "in_transaction", False):
            self.connection.commit()
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            yield self.connection
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def refresh_fts(self, file_id: str, name: str, path: str, text: str | None = None) -> None:
        row = self.connection.execute(
            "SELECT text FROM search_fts WHERE file_id = ? LIMIT 1", (file_id,)
        ).fetchone()
        preserved_text = text if text is not None else (row["text"] if row else "")
        self.connection.execute("DELETE FROM search_fts WHERE file_id = ?", (file_id,))
        self.connection.execute(
            "INSERT INTO search_fts(file_id, name, path, text) VALUES(?, ?, ?, ?)",
            (file_id, name, path, preserved_text or ""),
        )
