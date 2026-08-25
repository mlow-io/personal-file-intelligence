from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=2,
        name="ledger lifecycle and maintenance records",
        sql=r"""
        CREATE TABLE IF NOT EXISTS ledger_backups (
            backup_id TEXT PRIMARY KEY,
            destination_path TEXT NOT NULL,
            byte_size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            integrity_result TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS maintenance_runs (
            maintenance_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            details_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT
        );
        """,
    ),
)


LATEST_SCHEMA_VERSION = max(migration.version for migration in MIGRATIONS)

