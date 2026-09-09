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
    Migration(
        version=4,
        name="providers resumable job items and escalation policies",
        sql=r"""
        ALTER TABLE jobs ADD COLUMN workflow TEXT;
        ALTER TABLE jobs ADD COLUMN workflow_version TEXT;
        ALTER TABLE jobs ADD COLUMN policy_id TEXT;
        ALTER TABLE jobs ADD COLUMN cancelled_at TEXT;

        CREATE TABLE IF NOT EXISTS providers (
            provider_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            adapter TEXT NOT NULL,
            capabilities_json TEXT NOT NULL,
            config_json TEXT NOT NULL,
            config_hash TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS escalation_policies (
            policy_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            definition_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(name, version)
        );

        CREATE TABLE IF NOT EXISTS job_items (
            item_id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL REFERENCES jobs(job_id),
            file_id TEXT NOT NULL REFERENCES files(file_id),
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            tier_index INTEGER NOT NULL DEFAULT 0,
            provider_id TEXT REFERENCES providers(provider_id),
            attempt_count INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 1,
            lease_owner TEXT,
            lease_expires_at TEXT,
            artifact_id TEXT REFERENCES artifacts(artifact_id),
            requirement_json TEXT NOT NULL,
            last_error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(job_id, file_id, kind)
        );
        CREATE INDEX IF NOT EXISTS idx_job_items_claim
            ON job_items(job_id, state, tier_index, created_at);

        CREATE TABLE IF NOT EXISTS job_attempts (
            attempt_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES job_items(item_id),
            attempt_number INTEGER NOT NULL,
            tier_index INTEGER NOT NULL,
            provider_id TEXT NOT NULL REFERENCES providers(provider_id),
            worker_id TEXT NOT NULL,
            state TEXT NOT NULL,
            request_json TEXT NOT NULL,
            result_json TEXT,
            error TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(item_id, attempt_number)
        );
        """,
    ),
    Migration(
        version=5,
        name="typed query organization and saved rules",
        sql=r"""
        ALTER TABLE selections ADD COLUMN query_spec_hash TEXT;
        ALTER TABLE selections ADD COLUMN refreshed_from_selection_id TEXT REFERENCES selections(selection_id);
        CREATE INDEX IF NOT EXISTS idx_selections_query_snapshot
            ON selections(query_spec_hash, snapshot_hash);

        CREATE TABLE IF NOT EXISTS saved_rules (
            rule_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            query_spec_json TEXT NOT NULL,
            organization_spec_json TEXT NOT NULL,
            spec_hash TEXT NOT NULL,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(name, version)
        );

        CREATE TABLE IF NOT EXISTS rule_runs (
            run_id TEXT PRIMARY KEY,
            rule_id TEXT NOT NULL REFERENCES saved_rules(rule_id),
            mode TEXT NOT NULL,
            selection_id TEXT NOT NULL REFERENCES selections(selection_id),
            proposal_id TEXT REFERENCES proposals(proposal_id),
            snapshot_hash TEXT NOT NULL,
            plan_hash TEXT,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_rule_runs_rule ON rule_runs(rule_id, created_at);

        CREATE TABLE IF NOT EXISTS selection_refreshes (
            refresh_id TEXT PRIMARY KEY,
            previous_selection_id TEXT REFERENCES selections(selection_id),
            new_selection_id TEXT NOT NULL REFERENCES selections(selection_id),
            query_spec_hash TEXT NOT NULL,
            added_json TEXT NOT NULL,
            removed_json TEXT NOT NULL,
            unchanged_count INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    ),
    Migration(
        version=6,
        name="capability approvals root locks copy and quarantine",
        sql=r"""
        ALTER TABLE transactions ADD COLUMN approval_id TEXT;
        ALTER TABLE transactions ADD COLUMN recovery_json TEXT;
        ALTER TABLE operations ADD COLUMN destination_device INTEGER;
        ALTER TABLE operations ADD COLUMN destination_inode INTEGER;
        ALTER TABLE operations ADD COLUMN destination_size INTEGER;
        ALTER TABLE operations ADD COLUMN destination_mtime_ns INTEGER;
        ALTER TABLE operations ADD COLUMN destination_sha256 TEXT;
        ALTER TABLE operations ADD COLUMN result_file_id TEXT;
        ALTER TABLE operations ADD COLUMN expected_sha256 TEXT;

        CREATE TABLE IF NOT EXISTS capability_approvals (
            approval_id TEXT PRIMARY KEY,
            proposal_id TEXT NOT NULL REFERENCES proposals(proposal_id),
            plan_hash TEXT NOT NULL,
            actor TEXT NOT NULL,
            effects_json TEXT NOT NULL,
            root_ids_json TEXT NOT NULL,
            max_items INTEGER NOT NULL,
            max_bytes INTEGER NOT NULL,
            expires_at TEXT NOT NULL,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            consumed_at TEXT,
            transaction_id TEXT REFERENCES transactions(transaction_id)
        );

        CREATE TABLE IF NOT EXISTS root_locks (
            root_id TEXT PRIMARY KEY REFERENCES roots(root_id),
            owner_token TEXT NOT NULL,
            transaction_id TEXT,
            acquired_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quarantine_entries (
            entry_id TEXT PRIMARY KEY,
            operation_id TEXT NOT NULL UNIQUE REFERENCES operations(operation_id),
            file_id TEXT NOT NULL REFERENCES files(file_id),
            root_id TEXT NOT NULL REFERENCES roots(root_id),
            original_relative_path TEXT NOT NULL,
            quarantine_path TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            byte_size INTEGER NOT NULL,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            restored_at TEXT
        );
        """,
    ),
    Migration(
        version=7,
        name="evaluation sets model releases runs results and reports",
        sql=r"""
        CREATE TABLE IF NOT EXISTS model_releases (
            release_id TEXT PRIMARY KEY,
            provider_id TEXT NOT NULL REFERENCES providers(provider_id),
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            model_id TEXT NOT NULL,
            revision TEXT NOT NULL,
            artifact_sha256 TEXT,
            license TEXT,
            source_uri TEXT,
            config_json TEXT NOT NULL,
            release_hash TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(provider_id, name, version)
        );

        CREATE TABLE IF NOT EXISTS eval_sets (
            eval_set_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            task TEXT NOT NULL,
            evidence_kind TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            definition_hash TEXT NOT NULL,
            snapshot_hash TEXT NOT NULL,
            item_count INTEGER NOT NULL,
            state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(name, version)
        );

        CREATE TABLE IF NOT EXISTS eval_items (
            eval_item_id TEXT PRIMARY KEY,
            eval_set_id TEXT NOT NULL REFERENCES eval_sets(eval_set_id),
            ordinal INTEGER NOT NULL,
            file_id TEXT REFERENCES files(file_id),
            content_sha256 TEXT,
            split TEXT NOT NULL,
            input_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(eval_set_id, ordinal)
        );
        CREATE INDEX IF NOT EXISTS idx_eval_items_set_split ON eval_items(eval_set_id, split, ordinal);

        CREATE TABLE IF NOT EXISTS eval_annotations (
            annotation_id TEXT PRIMARY KEY,
            eval_item_id TEXT NOT NULL REFERENCES eval_items(eval_item_id),
            kind TEXT NOT NULL,
            value_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            reason TEXT NOT NULL,
            state TEXT NOT NULL,
            supersedes_annotation_id TEXT REFERENCES eval_annotations(annotation_id),
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_active_eval_annotation
            ON eval_annotations(eval_item_id, kind) WHERE state='active';

        CREATE TABLE IF NOT EXISTS eval_runs (
            eval_run_id TEXT PRIMARY KEY,
            eval_set_id TEXT NOT NULL REFERENCES eval_sets(eval_set_id),
            release_id TEXT NOT NULL REFERENCES model_releases(release_id),
            state TEXT NOT NULL,
            request_json TEXT NOT NULL,
            hardware_json TEXT NOT NULL,
            total_items INTEGER NOT NULL,
            completed_items INTEGER NOT NULL DEFAULT 0,
            failed_items INTEGER NOT NULL DEFAULT 0,
            aggregate_metrics_json TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            error TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_eval_runs_set_release ON eval_runs(eval_set_id, release_id, started_at);

        CREATE TABLE IF NOT EXISTS eval_results (
            eval_result_id TEXT PRIMARY KEY,
            eval_run_id TEXT NOT NULL REFERENCES eval_runs(eval_run_id),
            eval_item_id TEXT NOT NULL REFERENCES eval_items(eval_item_id),
            state TEXT NOT NULL,
            prediction_json TEXT,
            confidence REAL,
            latency_ms REAL,
            peak_memory_bytes INTEGER,
            input_tokens INTEGER,
            output_tokens INTEGER,
            api_cost_usd REAL,
            bytes_uploaded INTEGER NOT NULL DEFAULT 0,
            privacy_json TEXT NOT NULL,
            error TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(eval_run_id, eval_item_id)
        );

        CREATE TABLE IF NOT EXISTS eval_reports (
            eval_report_id TEXT PRIMARY KEY,
            eval_run_id TEXT NOT NULL REFERENCES eval_runs(eval_run_id),
            format TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    ),
    Migration(
        version=8,
        name="artifact-bound vector representations",
        sql=r"""
        CREATE TABLE IF NOT EXISTS vector_artifacts (
            vector_id TEXT PRIMARY KEY,
            artifact_id TEXT NOT NULL UNIQUE REFERENCES artifacts(artifact_id),
            dims INTEGER NOT NULL,
            dtype TEXT NOT NULL,
            normalization TEXT NOT NULL,
            vector_blob BLOB NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    ),
    Migration(
        version=9,
        name="durable scan generations and materialization state",
        sql=r"""
        ALTER TABLE roots ADD COLUMN last_complete_scan_id TEXT REFERENCES scans(scan_id);

        ALTER TABLE scans ADD COLUMN hydration_policy TEXT NOT NULL DEFAULT 'local_only';
        ALTER TABLE scans ADD COLUMN include_hidden INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN enumeration_complete INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN missing_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN skipped_hydration_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN stale_input_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN reused_hash_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN audit_rehash_count INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE scans ADD COLUMN errors_json TEXT NOT NULL DEFAULT '[]';
        ALTER TABLE scans ADD COLUMN checkpoint_json TEXT NOT NULL DEFAULT '{}';
        ALTER TABLE scans ADD COLUMN lease_owner TEXT;
        ALTER TABLE scans ADD COLUMN lease_expires_at TEXT;
        ALTER TABLE scans ADD COLUMN heartbeat_at TEXT;

        ALTER TABLE files ADD COLUMN materialization_state TEXT NOT NULL DEFAULT 'unknown';
        ALTER TABLE files ADD COLUMN materialization_checked_at TEXT;

        UPDATE scans
        SET state='complete', enumeration_complete=1
        WHERE state='completed';

        UPDATE scans
        SET state='failed', completed_at=COALESCE(completed_at, CURRENT_TIMESTAMP),
            enumeration_complete=0, error_count=error_count + 1,
            errors_json='[{"kind":"migration_recovery","error":"running scan was interrupted before schema v9"}]'
        WHERE state='running';

        CREATE INDEX IF NOT EXISTS idx_files_root_scan_status
            ON files(root_id, last_scan_id, status);
        CREATE INDEX IF NOT EXISTS idx_scans_root_started
            ON scans(root_id, started_at);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_one_running_scan_per_root
            ON scans(root_id) WHERE state='running';
        """,
    ),
    Migration(
        version=10,
        name="durable bounded pipeline runs and steps",
        sql=r"""
        CREATE TABLE IF NOT EXISTS pipeline_runs (
            run_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            schema_version INTEGER NOT NULL,
            root_ids_json TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            spec_hash TEXT NOT NULL,
            state TEXT NOT NULL,
            started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            error TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_pipeline_runs_kind_started
            ON pipeline_runs(kind, started_at);

        CREATE TABLE IF NOT EXISTS pipeline_steps (
            step_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,
            name TEXT NOT NULL,
            state TEXT NOT NULL,
            attempt_count INTEGER NOT NULL DEFAULT 0,
            handle_type TEXT,
            handle_id TEXT,
            result_json TEXT,
            error TEXT,
            started_at TEXT,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(run_id, ordinal),
            UNIQUE(run_id, name)
        );
        CREATE INDEX IF NOT EXISTS idx_pipeline_steps_run_state
            ON pipeline_steps(run_id, state, ordinal);

        CREATE TABLE IF NOT EXISTS pipeline_step_attempts (
            step_attempt_id TEXT PRIMARY KEY,
            step_id TEXT NOT NULL REFERENCES pipeline_steps(step_id) ON DELETE CASCADE,
            attempt_number INTEGER NOT NULL,
            state TEXT NOT NULL,
            handle_type TEXT,
            handle_id TEXT,
            result_json TEXT,
            error TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(step_id, attempt_number)
        );
        CREATE INDEX IF NOT EXISTS idx_pipeline_step_attempts_step
            ON pipeline_step_attempts(step_id, attempt_number);
        """,
    ),
    Migration(
        version=11,
        name="immutable workflow and provider release bindings",
        sql=r"""
        CREATE TABLE IF NOT EXISTS workflow_releases (
            workflow_release_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            definition_json TEXT NOT NULL,
            definition_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            UNIQUE(name, version)
        );

        CREATE TABLE IF NOT EXISTS provider_releases (
            provider_release_id TEXT PRIMARY KEY,
            provider_id TEXT NOT NULL,
            adapter TEXT NOT NULL,
            capabilities_json TEXT NOT NULL,
            config_json TEXT NOT NULL,
            config_hash TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            manifest_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            UNIQUE(provider_id, manifest_hash)
        );
        CREATE INDEX IF NOT EXISTS idx_provider_releases_provider
            ON provider_releases(provider_id, created_at);

        ALTER TABLE providers ADD COLUMN current_release_id TEXT REFERENCES provider_releases(provider_release_id);
        ALTER TABLE evidence_requirements ADD COLUMN workflow_release_id TEXT REFERENCES workflow_releases(workflow_release_id);
        ALTER TABLE jobs ADD COLUMN workflow_release_id TEXT REFERENCES workflow_releases(workflow_release_id);
        ALTER TABLE job_items ADD COLUMN provider_release_id TEXT REFERENCES provider_releases(provider_release_id);
        ALTER TABLE job_attempts ADD COLUMN provider_release_id TEXT REFERENCES provider_releases(provider_release_id);
        ALTER TABLE job_attempts ADD COLUMN measurements_json TEXT NOT NULL DEFAULT '{}';
        ALTER TABLE model_releases ADD COLUMN provider_release_id TEXT REFERENCES provider_releases(provider_release_id);
        """,
    ),
    Migration(
        version=12,
        name="append only artifact generations and content evidence reuse",
        sql=r"""
        CREATE TABLE IF NOT EXISTS content_evidence (
            content_evidence_id TEXT PRIMARY KEY,
            content_sha256 TEXT NOT NULL REFERENCES content_objects(sha256),
            kind TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_release_id TEXT REFERENCES provider_releases(provider_release_id),
            model TEXT NOT NULL,
            version TEXT NOT NULL,
            config_hash TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL,
            payload_json TEXT NOT NULL,
            result_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(content_sha256, kind, provider, model, version, config_hash, input_hash, result_hash)
        );
        CREATE INDEX IF NOT EXISTS idx_content_evidence_lookup
            ON content_evidence(content_sha256, kind, provider, status, created_at);

        PRAGMA foreign_keys=OFF;
        PRAGMA legacy_alter_table=ON;
        ALTER TABLE artifacts RENAME TO artifacts_v11;

        CREATE TABLE artifacts (
            artifact_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL REFERENCES files(file_id),
            content_sha256 TEXT,
            kind TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_release_id TEXT REFERENCES provider_releases(provider_release_id),
            model TEXT NOT NULL,
            version TEXT NOT NULL,
            config_hash TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL,
            payload_json TEXT NOT NULL,
            result_hash TEXT NOT NULL,
            generation INTEGER NOT NULL DEFAULT 1,
            content_evidence_id TEXT REFERENCES content_evidence(content_evidence_id),
            created_at TEXT NOT NULL,
            UNIQUE(file_id, kind, provider, model, version, config_hash, input_hash, result_hash)
        );

        INSERT INTO artifacts(
            artifact_id, file_id, content_sha256, kind, provider, model, version,
            config_hash, input_hash, status, confidence, payload_json, result_hash,
            generation, created_at
        )
        SELECT artifact_id, file_id, content_sha256, kind, provider, model, version,
               config_hash, input_hash, status, confidence, payload_json, artifact_id,
               1, created_at
        FROM artifacts_v11;

        DROP TABLE artifacts_v11;
        CREATE INDEX idx_artifacts_file_kind ON artifacts(file_id, kind, created_at);
        CREATE INDEX idx_artifacts_content_evidence ON artifacts(content_evidence_id);
        PRAGMA legacy_alter_table=OFF;
        PRAGMA foreign_keys=ON;
        """,
    ),
    Migration(
        version=13,
        name="enforce immutable evidence and release records",
        sql=r"""
        CREATE TRIGGER immutable_artifacts_update
        BEFORE UPDATE ON artifacts BEGIN
            SELECT RAISE(ABORT, 'artifacts are immutable');
        END;
        CREATE TRIGGER immutable_artifacts_delete
        BEFORE DELETE ON artifacts BEGIN
            SELECT RAISE(ABORT, 'artifacts are immutable');
        END;
        CREATE TRIGGER immutable_content_evidence_update
        BEFORE UPDATE ON content_evidence BEGIN
            SELECT RAISE(ABORT, 'content evidence is immutable');
        END;
        CREATE TRIGGER immutable_content_evidence_delete
        BEFORE DELETE ON content_evidence BEGIN
            SELECT RAISE(ABORT, 'content evidence is immutable');
        END;
        CREATE TRIGGER immutable_vector_artifacts_update
        BEFORE UPDATE ON vector_artifacts BEGIN
            SELECT RAISE(ABORT, 'artifact vectors are immutable');
        END;
        CREATE TRIGGER immutable_vector_artifacts_delete
        BEFORE DELETE ON vector_artifacts BEGIN
            SELECT RAISE(ABORT, 'artifact vectors are immutable');
        END;
        CREATE TRIGGER immutable_artifact_inputs_update
        BEFORE UPDATE ON artifact_inputs BEGIN
            SELECT RAISE(ABORT, 'artifact provenance is immutable');
        END;
        CREATE TRIGGER immutable_artifact_inputs_delete
        BEFORE DELETE ON artifact_inputs BEGIN
            SELECT RAISE(ABORT, 'artifact provenance is immutable');
        END;
        CREATE TRIGGER immutable_workflow_releases_update
        BEFORE UPDATE ON workflow_releases BEGIN
            SELECT RAISE(ABORT, 'workflow releases are immutable');
        END;
        CREATE TRIGGER immutable_workflow_releases_delete
        BEFORE DELETE ON workflow_releases BEGIN
            SELECT RAISE(ABORT, 'workflow releases are immutable');
        END;
        CREATE TRIGGER immutable_provider_releases_update
        BEFORE UPDATE ON provider_releases BEGIN
            SELECT RAISE(ABORT, 'provider releases are immutable');
        END;
        CREATE TRIGGER immutable_provider_releases_delete
        BEFORE DELETE ON provider_releases BEGIN
            SELECT RAISE(ABORT, 'provider releases are immutable');
        END;
        """,
    ),
    Migration(
        version=14,
        name="migrate legacy vectors into immutable artifact vectors",
        sql=r"""
        INSERT INTO artifacts(
            artifact_id, file_id, content_sha256, kind, provider, provider_release_id,
            model, version, config_hash, input_hash, status, confidence, payload_json,
            result_hash, generation, content_evidence_id, created_at
        )
        SELECT
            lower(hex(randomblob(16))), v.file_id, f.content_sha256,
            CASE WHEN v.kind='text' THEN 'embedding.text' ELSE v.kind END,
            v.provider, NULL, v.model, v.version, 'legacy-vector-import',
            COALESCE(f.content_sha256, printf('%d:%d', f.byte_size, f.mtime_ns)),
            'completed', NULL,
            json_object('dimensions', v.dims, 'dtype', 'float32', 'normalization', 'l2'),
            lower(hex(v.vector_blob)), 1, NULL, v.created_at
        FROM vectors v JOIN files f ON f.file_id=v.file_id
        WHERE NOT EXISTS (
            SELECT 1 FROM artifacts a
            WHERE a.file_id=v.file_id
              AND a.kind=CASE WHEN v.kind='text' THEN 'embedding.text' ELSE v.kind END
              AND a.provider=v.provider AND a.model=v.model AND a.version=v.version
              AND a.result_hash=lower(hex(v.vector_blob))
        );

        INSERT OR IGNORE INTO vector_artifacts(
            vector_id, artifact_id, dims, dtype, normalization, vector_blob, created_at
        )
        SELECT lower(hex(randomblob(16))), a.artifact_id, v.dims, 'float32', 'l2',
               v.vector_blob, v.created_at
        FROM vectors v JOIN artifacts a
          ON a.file_id=v.file_id
         AND a.kind=CASE WHEN v.kind='text' THEN 'embedding.text' ELSE v.kind END
         AND a.provider=v.provider AND a.model=v.model AND a.version=v.version
         AND a.result_hash=lower(hex(v.vector_blob));

        DELETE FROM vectors;
        """,
    ),
    Migration(
        version=15,
        name="persist evaluation provider and retrieval measurements",
        sql=r"""
        ALTER TABLE eval_results ADD COLUMN measurements_json TEXT NOT NULL DEFAULT '{}';
        """,
    ),
    Migration(
        version=16,
        name="immutable bounded document segment vectors",
        sql=r"""
        CREATE TABLE IF NOT EXISTS segment_vector_artifacts (
            segment_vector_id TEXT PRIMARY KEY,
            artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
            job_id TEXT REFERENCES jobs(job_id),
            ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
            source_kind TEXT NOT NULL,
            character_start INTEGER NOT NULL CHECK(character_start >= 0),
            character_end INTEGER NOT NULL CHECK(character_end > character_start),
            text_sha256 TEXT NOT NULL CHECK(length(text_sha256) = 64),
            token_count INTEGER NOT NULL CHECK(token_count > 0),
            dims INTEGER NOT NULL CHECK(dims > 0),
            dtype TEXT NOT NULL,
            normalization TEXT NOT NULL,
            vector_blob BLOB NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(artifact_id, ordinal)
        );
        CREATE INDEX IF NOT EXISTS idx_segment_vector_artifacts_artifact
            ON segment_vector_artifacts(artifact_id, ordinal);
        CREATE INDEX IF NOT EXISTS idx_segment_vector_artifacts_job
            ON segment_vector_artifacts(job_id);

        DROP TRIGGER IF EXISTS immutable_segment_vector_artifacts_update;
        CREATE TRIGGER immutable_segment_vector_artifacts_update
        BEFORE UPDATE ON segment_vector_artifacts BEGIN
            SELECT RAISE(ABORT, 'segment vectors are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_segment_vector_artifacts_delete;
        CREATE TRIGGER immutable_segment_vector_artifacts_delete
        BEFORE DELETE ON segment_vector_artifacts BEGIN
            SELECT RAISE(ABORT, 'segment vectors are immutable');
        END;
        """,
    ),
    Migration(
        version=17,
        name="immutable bounded cluster runs interpretations and revisions",
        sql=r"""
        CREATE TABLE IF NOT EXISTS cluster_runs (
            cluster_run_id TEXT PRIMARY KEY,
            selection_id TEXT NOT NULL REFERENCES selections(selection_id),
            base_cluster_run_id TEXT REFERENCES cluster_runs(cluster_run_id),
            schema_version INTEGER NOT NULL,
            algorithm TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            spec_hash TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            signal_bindings_json TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('completed', 'failed')),
            item_count INTEGER NOT NULL CHECK(item_count >= 0),
            clustered_item_count INTEGER NOT NULL CHECK(clustered_item_count >= 0),
            noise_item_count INTEGER NOT NULL CHECK(noise_item_count >= 0),
            group_count INTEGER NOT NULL CHECK(group_count >= 0),
            measurements_json TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            error TEXT,
            UNIQUE(selection_id, spec_hash, input_hash, state)
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_runs_selection_created
            ON cluster_runs(selection_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_cluster_runs_base
            ON cluster_runs(base_cluster_run_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS cluster_groups (
            cluster_group_id TEXT PRIMARY KEY,
            cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
            group_kind TEXT NOT NULL CHECK(group_kind IN ('exact', 'inferred', 'noise', 'derived')),
            member_count INTEGER NOT NULL CHECK(member_count >= 0),
            cohesion REAL,
            exemplar_file_id TEXT REFERENCES files(file_id),
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(cluster_run_id, ordinal)
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_groups_run_ordinal
            ON cluster_groups(cluster_run_id, ordinal);

        CREATE TABLE IF NOT EXISTS cluster_memberships (
            cluster_membership_id TEXT PRIMARY KEY,
            cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            cluster_group_id TEXT REFERENCES cluster_groups(cluster_group_id),
            file_id TEXT NOT NULL REFERENCES files(file_id),
            state TEXT NOT NULL CHECK(state IN ('member', 'noise', 'excluded')),
            confidence REAL CHECK(confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
            signals_json TEXT NOT NULL,
            explanation_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(cluster_run_id, file_id)
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_memberships_run_group
            ON cluster_memberships(cluster_run_id, cluster_group_id, file_id);
        CREATE INDEX IF NOT EXISTS idx_cluster_memberships_file
            ON cluster_memberships(file_id, created_at DESC);
        DROP TRIGGER IF EXISTS cluster_memberships_group_run_match;
        CREATE TRIGGER cluster_memberships_group_run_match
        BEFORE INSERT ON cluster_memberships
        WHEN NEW.cluster_group_id IS NOT NULL
             AND NOT EXISTS(
                 SELECT 1 FROM cluster_groups
                 WHERE cluster_group_id=NEW.cluster_group_id AND cluster_run_id=NEW.cluster_run_id
             )
        BEGIN
            SELECT RAISE(ABORT, 'cluster membership group must belong to its cluster run');
        END;

        CREATE TABLE IF NOT EXISTS cluster_validations (
            cluster_validation_id TEXT PRIMARY KEY,
            cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            metric TEXT NOT NULL,
            applicability TEXT NOT NULL CHECK(applicability IN ('applicable', 'inapplicable', 'insufficient-evidence')),
            value REAL,
            details_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(cluster_run_id, metric)
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_validations_run
            ON cluster_validations(cluster_run_id, metric);

        CREATE TABLE IF NOT EXISTS cluster_interpretations (
            cluster_interpretation_id TEXT PRIMARY KEY,
            cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            cluster_group_id TEXT REFERENCES cluster_groups(cluster_group_id),
            authority TEXT NOT NULL CHECK(authority IN ('agent-suggested', 'owner-confirmed')),
            actor TEXT NOT NULL,
            provider TEXT,
            model TEXT,
            version TEXT,
            label TEXT,
            category TEXT,
            description TEXT,
            confidence REAL CHECK(confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
            labelability TEXT CHECK(labelability IS NULL OR labelability IN ('supported', 'unsupported', 'insufficient-evidence')),
            organization_utility TEXT CHECK(organization_utility IS NULL OR organization_utility IN ('supported', 'unsupported', 'insufficient-evidence')),
            supporting_file_ids_json TEXT NOT NULL,
            alternatives_json TEXT NOT NULL,
            operations_json TEXT NOT NULL,
            missing_evidence_json TEXT NOT NULL,
            supersedes_interpretation_id TEXT REFERENCES cluster_interpretations(cluster_interpretation_id),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_interpretations_run_group
            ON cluster_interpretations(cluster_run_id, cluster_group_id, created_at DESC);
        DROP TRIGGER IF EXISTS cluster_interpretations_group_run_match;
        CREATE TRIGGER cluster_interpretations_group_run_match
        BEFORE INSERT ON cluster_interpretations
        WHEN NEW.cluster_group_id IS NOT NULL
             AND NOT EXISTS(
                 SELECT 1 FROM cluster_groups
                 WHERE cluster_group_id=NEW.cluster_group_id AND cluster_run_id=NEW.cluster_run_id
             )
        BEGIN
            SELECT RAISE(ABORT, 'cluster interpretation group must belong to its cluster run');
        END;

        CREATE TABLE IF NOT EXISTS cluster_revisions (
            cluster_revision_id TEXT PRIMARY KEY,
            base_cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            derived_cluster_run_id TEXT NOT NULL REFERENCES cluster_runs(cluster_run_id),
            revision_hash TEXT NOT NULL UNIQUE,
            authority TEXT NOT NULL CHECK(authority IN ('agent-suggested', 'owner-confirmed')),
            actor TEXT NOT NULL,
            operations_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cluster_revisions_base
            ON cluster_revisions(base_cluster_run_id, created_at DESC);

        DROP TRIGGER IF EXISTS immutable_cluster_runs_update;
        CREATE TRIGGER immutable_cluster_runs_update
        BEFORE UPDATE ON cluster_runs BEGIN
            SELECT RAISE(ABORT, 'cluster runs are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_runs_delete;
        CREATE TRIGGER immutable_cluster_runs_delete
        BEFORE DELETE ON cluster_runs BEGIN
            SELECT RAISE(ABORT, 'cluster runs are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_groups_update;
        CREATE TRIGGER immutable_cluster_groups_update
        BEFORE UPDATE ON cluster_groups BEGIN
            SELECT RAISE(ABORT, 'cluster groups are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_groups_delete;
        CREATE TRIGGER immutable_cluster_groups_delete
        BEFORE DELETE ON cluster_groups BEGIN
            SELECT RAISE(ABORT, 'cluster groups are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_memberships_update;
        CREATE TRIGGER immutable_cluster_memberships_update
        BEFORE UPDATE ON cluster_memberships BEGIN
            SELECT RAISE(ABORT, 'cluster memberships are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_memberships_delete;
        CREATE TRIGGER immutable_cluster_memberships_delete
        BEFORE DELETE ON cluster_memberships BEGIN
            SELECT RAISE(ABORT, 'cluster memberships are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_validations_update;
        CREATE TRIGGER immutable_cluster_validations_update
        BEFORE UPDATE ON cluster_validations BEGIN
            SELECT RAISE(ABORT, 'cluster validations are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_validations_delete;
        CREATE TRIGGER immutable_cluster_validations_delete
        BEFORE DELETE ON cluster_validations BEGIN
            SELECT RAISE(ABORT, 'cluster validations are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_interpretations_update;
        CREATE TRIGGER immutable_cluster_interpretations_update
        BEFORE UPDATE ON cluster_interpretations BEGIN
            SELECT RAISE(ABORT, 'cluster interpretations are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_interpretations_delete;
        CREATE TRIGGER immutable_cluster_interpretations_delete
        BEFORE DELETE ON cluster_interpretations BEGIN
            SELECT RAISE(ABORT, 'cluster interpretations are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_revisions_update;
        CREATE TRIGGER immutable_cluster_revisions_update
        BEFORE UPDATE ON cluster_revisions BEGIN
            SELECT RAISE(ABORT, 'cluster revisions are immutable');
        END;
        DROP TRIGGER IF EXISTS immutable_cluster_revisions_delete;
        CREATE TRIGGER immutable_cluster_revisions_delete
        BEFORE DELETE ON cluster_revisions BEGIN
            SELECT RAISE(ABORT, 'cluster revisions are immutable');
        END;
        """,
    ),
    Migration(
        version=18,
        name="durable case envelope append only events and typed links",
        sql=r"""
        CREATE TABLE IF NOT EXISTS cases (
            case_id TEXT PRIMARY KEY,
            schema_version INTEGER NOT NULL CHECK(schema_version = 1),
            objective TEXT NOT NULL,
            operating_mode TEXT NOT NULL CHECK(operating_mode IN ('read_only', 'shadow_organization')),
            constraints_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('open', 'waiting-for-review', 'ready', 'completed', 'abandoned')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cases_status_created
            ON cases(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS case_roots (
            case_root_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(case_id),
            path TEXT NOT NULL,
            root_id TEXT REFERENCES roots(root_id),
            preview_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(case_id, path)
        );
        CREATE INDEX IF NOT EXISTS idx_case_roots_case ON case_roots(case_id, created_at);

        CREATE TABLE IF NOT EXISTS case_links (
            case_link_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(case_id),
            link_type TEXT NOT NULL CHECK(link_type IN (
                'root', 'pipeline-run', 'job', 'selection', 'cluster-run',
                'proposal', 'transaction'
            )),
            target_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(case_id, link_type, target_id)
        );
        CREATE INDEX IF NOT EXISTS idx_case_links_case_type
            ON case_links(case_id, link_type, created_at DESC);

        CREATE TABLE IF NOT EXISTS case_events (
            case_event_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(case_id),
            event_type TEXT NOT NULL CHECK(event_type IN (
                'created', 'status-changed', 'root-proposed', 'root-admitted',
                'linked', 'resumed', 'note'
            )),
            actor TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_case_events_case_created
            ON case_events(case_id, created_at DESC);

        DROP TRIGGER IF EXISTS cases_immutable_envelope_update;
        CREATE TRIGGER cases_immutable_envelope_update
        BEFORE UPDATE ON cases
        WHEN OLD.case_id <> NEW.case_id
             OR OLD.schema_version <> NEW.schema_version
             OR OLD.objective <> NEW.objective
             OR OLD.operating_mode <> NEW.operating_mode
             OR OLD.constraints_json <> NEW.constraints_json
             OR OLD.created_at <> NEW.created_at
        BEGIN
            SELECT RAISE(ABORT, 'case objective, mode, and constraints are immutable; append an event instead');
        END;

        DROP TRIGGER IF EXISTS cases_no_delete;
        CREATE TRIGGER cases_no_delete
        BEFORE DELETE ON cases BEGIN
            SELECT RAISE(ABORT, 'cases are durable; mark the case abandoned instead');
        END;

        DROP TRIGGER IF EXISTS case_roots_admission_only_update;
        CREATE TRIGGER case_roots_admission_only_update
        BEFORE UPDATE ON case_roots
        WHEN OLD.case_root_id <> NEW.case_root_id
             OR OLD.case_id <> NEW.case_id
             OR OLD.path <> NEW.path
             OR OLD.preview_json <> NEW.preview_json
             OR OLD.created_at <> NEW.created_at
             OR (OLD.root_id IS NOT NULL AND (NEW.root_id IS NULL OR NEW.root_id <> OLD.root_id))
        BEGIN
            SELECT RAISE(ABORT, 'case roots are append-only; only admission of a proposed root may set root_id');
        END;

        DROP TRIGGER IF EXISTS case_roots_no_delete;
        CREATE TRIGGER case_roots_no_delete
        BEFORE DELETE ON case_roots BEGIN
            SELECT RAISE(ABORT, 'case roots are append-only');
        END;

        DROP TRIGGER IF EXISTS immutable_case_links_update;
        CREATE TRIGGER immutable_case_links_update
        BEFORE UPDATE ON case_links BEGIN
            SELECT RAISE(ABORT, 'case links are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_case_links_delete;
        CREATE TRIGGER immutable_case_links_delete
        BEFORE DELETE ON case_links BEGIN
            SELECT RAISE(ABORT, 'case links are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_case_events_update;
        CREATE TRIGGER immutable_case_events_update
        BEFORE UPDATE ON case_events BEGIN
            SELECT RAISE(ABORT, 'case events are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_case_events_delete;
        CREATE TRIGGER immutable_case_events_delete
        BEFORE DELETE ON case_events BEGIN
            SELECT RAISE(ABORT, 'case events are append-only');
        END;
        """,
    ),
    Migration(
        version=19,
        name="durable pipeline microbatch release registry",
        sql=r"""
        CREATE TABLE IF NOT EXISTS pipeline_releases (
            release_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id),
            step_id TEXT NOT NULL REFERENCES pipeline_steps(step_id),
            scan_id TEXT NOT NULL REFERENCES scans(scan_id),
            checkpoint_hash TEXT NOT NULL,
            selection_id TEXT NOT NULL REFERENCES selections(selection_id),
            job_id TEXT REFERENCES jobs(job_id),
            state TEXT NOT NULL CHECK(state IN (
                'registered', 'dispatched', 'running', 'complete', 'partial', 'failed'
            )),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(step_id, scan_id, checkpoint_hash)
        );
        CREATE INDEX IF NOT EXISTS idx_pipeline_releases_run_step
            ON pipeline_releases(run_id, step_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_pipeline_releases_job
            ON pipeline_releases(job_id);
        """,
    ),
    Migration(
        version=20,
        name="append only bounded inspection attempts",
        sql=r"""
        CREATE TABLE IF NOT EXISTS inspection_attempts (
            inspection_attempt_id TEXT PRIMARY KEY,
            case_id TEXT REFERENCES cases(case_id),
            schema_version INTEGER NOT NULL CHECK(schema_version = 1),
            subject_kind TEXT NOT NULL,
            subject_handle TEXT NOT NULL,
            reason TEXT NOT NULL,
            actor TEXT NOT NULL,
            tool TEXT NOT NULL,
            tool_version TEXT NOT NULL,
            model TEXT NOT NULL,
            model_version TEXT NOT NULL,
            scope_json TEXT NOT NULL,
            findings_json TEXT NOT NULL,
            failures_json TEXT NOT NULL,
            fallbacks_json TEXT NOT NULL,
            source_identity_recheck_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_inspection_attempts_case_created
            ON inspection_attempts(case_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_inspection_attempts_subject_created
            ON inspection_attempts(subject_kind, subject_handle, created_at DESC);

        DROP TRIGGER IF EXISTS immutable_inspection_attempts_update;
        CREATE TRIGGER immutable_inspection_attempts_update
        BEFORE UPDATE ON inspection_attempts BEGIN
            SELECT RAISE(ABORT, 'inspection attempts are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_inspection_attempts_delete;
        CREATE TRIGGER immutable_inspection_attempts_delete
        BEFORE DELETE ON inspection_attempts BEGIN
            SELECT RAISE(ABORT, 'inspection attempts are append-only');
        END;
        """,
    ),
    Migration(
        version=21,
        name="case scoped append only typed review inbox",
        sql=r"""
        CREATE TABLE IF NOT EXISTS review_items (
            review_item_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(case_id),
            schema_version INTEGER NOT NULL CHECK(schema_version = 1),
            review_kind TEXT NOT NULL CHECK(review_kind IN (
                'ambiguity', 'evidence-conflict', 'evidence-missing',
                'enrichment-request', 'cluster-decision',
                'compound-file-uncertainty', 'organization-choice'
            )),
            subject_kind TEXT NOT NULL,
            subject_handle TEXT NOT NULL,
            reason TEXT NOT NULL,
            requested_action TEXT NOT NULL,
            priority TEXT NOT NULL CHECK(priority IN ('low', 'normal', 'high')),
            evidence_json TEXT NOT NULL,
            suggestion_json TEXT,
            actor TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_review_items_case_created
            ON review_items(case_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_review_items_case_kind
            ON review_items(case_id, review_kind, created_at DESC);

        CREATE TABLE IF NOT EXISTS review_decisions (
            review_decision_id TEXT PRIMARY KEY,
            review_item_id TEXT NOT NULL REFERENCES review_items(review_item_id),
            schema_version INTEGER NOT NULL CHECK(schema_version = 1),
            disposition TEXT NOT NULL CHECK(disposition IN (
                'resolved', 'deferred', 'superseded', 'dismissed'
            )),
            actor TEXT NOT NULL,
            rationale TEXT NOT NULL,
            outcome_json TEXT NOT NULL,
            supersedes_review_decision_id TEXT REFERENCES review_decisions(review_decision_id),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_review_decisions_item_created
            ON review_decisions(review_item_id, created_at DESC);

        DROP TRIGGER IF EXISTS immutable_review_items_update;
        CREATE TRIGGER immutable_review_items_update
        BEFORE UPDATE ON review_items BEGIN
            SELECT RAISE(ABORT, 'review items are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_review_items_delete;
        CREATE TRIGGER immutable_review_items_delete
        BEFORE DELETE ON review_items BEGIN
            SELECT RAISE(ABORT, 'review items are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_review_decisions_update;
        CREATE TRIGGER immutable_review_decisions_update
        BEFORE UPDATE ON review_decisions BEGIN
            SELECT RAISE(ABORT, 'review decisions are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_review_decisions_delete;
        CREATE TRIGGER immutable_review_decisions_delete
        BEFORE DELETE ON review_decisions BEGIN
            SELECT RAISE(ABORT, 'review decisions are append-only');
        END;
        """,
    ),
    Migration(
        version=22,
        name="append only bounded case outcome and impact receipts",
        sql=r"""
        CREATE TABLE IF NOT EXISTS case_outcomes (
            case_outcome_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(case_id),
            schema_version INTEGER NOT NULL CHECK(schema_version = 1),
            goal_status TEXT NOT NULL CHECK(goal_status IN (
                'met', 'partially-met', 'not-met', 'stopped'
            )),
            summary TEXT NOT NULL,
            actor TEXT NOT NULL,
            work_json TEXT NOT NULL,
            source_changes_json TEXT NOT NULL,
            impacts_json TEXT NOT NULL,
            recovery_json TEXT NOT NULL,
            resource_savings_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_case_outcomes_case_created
            ON case_outcomes(case_id, created_at DESC);

        DROP TRIGGER IF EXISTS immutable_case_outcomes_update;
        CREATE TRIGGER immutable_case_outcomes_update
        BEFORE UPDATE ON case_outcomes BEGIN
            SELECT RAISE(ABORT, 'case outcomes are append-only');
        END;
        DROP TRIGGER IF EXISTS immutable_case_outcomes_delete;
        CREATE TRIGGER immutable_case_outcomes_delete
        BEFORE DELETE ON case_outcomes BEGIN
            SELECT RAISE(ABORT, 'case outcomes are append-only');
        END;
        """,
    ),
    Migration(
        version=23,
        name="first class directory tree and rollup hierarchy",
        sql=r"""
        CREATE TABLE IF NOT EXISTS directories (
            dir_id TEXT PRIMARY KEY,
            root_id TEXT NOT NULL REFERENCES roots(root_id),
            parent_dir_id TEXT REFERENCES directories(dir_id),
            relative_path TEXT NOT NULL,
            name TEXT NOT NULL,
            depth INTEGER NOT NULL,
            cached_file_count INTEGER NOT NULL DEFAULT 0,
            cached_byte_size INTEGER NOT NULL DEFAULT 0,
            last_seen_at TEXT NOT NULL,
            UNIQUE(root_id, relative_path)
        );
        CREATE INDEX IF NOT EXISTS idx_dir_parent ON directories(root_id, parent_dir_id);
        """,
    ),
)


LATEST_SCHEMA_VERSION = max(migration.version for migration in MIGRATIONS)
