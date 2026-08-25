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
    Migration(
        version=3,
        name="evidence graph requirements taxonomies and relationships",
        sql=r"""
        CREATE TABLE IF NOT EXISTS artifact_inputs (
            artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id) ON DELETE CASCADE,
            input_artifact_id TEXT REFERENCES artifacts(artifact_id),
            input_file_id TEXT REFERENCES files(file_id),
            role TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK(input_artifact_id IS NOT NULL OR input_file_id IS NOT NULL),
            UNIQUE(artifact_id, input_artifact_id, input_file_id, role)
        );

        CREATE TABLE IF NOT EXISTS evidence_requirements (
            requirement_id TEXT PRIMARY KEY,
            workflow TEXT NOT NULL,
            workflow_version TEXT NOT NULL,
            kind TEXT NOT NULL,
            required INTEGER NOT NULL DEFAULT 1,
            max_age_seconds INTEGER,
            minimum_confidence REAL,
            provider TEXT,
            applies_to_json TEXT NOT NULL,
            config_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(workflow, workflow_version, kind, provider)
        );
        CREATE INDEX IF NOT EXISTS idx_requirements_workflow
            ON evidence_requirements(workflow, workflow_version);

        CREATE TABLE IF NOT EXISTS user_corrections (
            correction_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL REFERENCES files(file_id),
            kind TEXT NOT NULL,
            value_json TEXT NOT NULL,
            reason TEXT NOT NULL,
            actor TEXT NOT NULL,
            state TEXT NOT NULL,
            supersedes_correction_id TEXT REFERENCES user_corrections(correction_id),
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_correction
            ON user_corrections(file_id, kind) WHERE state='active';

        CREATE TABLE IF NOT EXISTS taxonomies (
            taxonomy_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            definition_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(name, version)
        );

        CREATE TABLE IF NOT EXISTS relationships (
            relationship_id TEXT PRIMARY KEY,
            source_file_id TEXT NOT NULL REFERENCES files(file_id),
            target_file_id TEXT NOT NULL REFERENCES files(file_id),
            relation_type TEXT NOT NULL,
            authority TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            version TEXT NOT NULL,
            confidence REAL,
            evidence_artifact_id TEXT REFERENCES artifacts(artifact_id),
            review_status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK(source_file_id <> target_file_id),
            UNIQUE(source_file_id, target_file_id, relation_type, provider, model, version)
        );
        CREATE INDEX IF NOT EXISTS idx_relationships_source ON relationships(source_file_id, relation_type);
        CREATE INDEX IF NOT EXISTS idx_relationships_target ON relationships(target_file_id, relation_type);
        """,
    ),
)


LATEST_SCHEMA_VERSION = max(migration.version for migration in MIGRATIONS)
