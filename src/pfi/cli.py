from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .agentapi import (
    AGENT_COMMANDS,
    DEFAULT_CONTEXT_MAX_BYTES,
    PFIError,
    capabilities,
    case_context,
    error_envelope,
    explain,
)
from .config import load_settings
from .db import Ledger
from .tasks import (
    DEFAULT_TASK_MAX_BYTES,
    TASK_COMMANDS,
    apply_task,
    enrich_task,
    find_task,
    inspect_task,
    organize_task,
    resume_task,
    review_task,
    start_task,
    undo_task,
    verify_task,
)
from .evidence import enrich_text, import_artifacts, list_artifacts, query_artifacts, records_for_agent_review
from .ml import embed_text, run_sensitive_media_pipeline, semantic_search
from .maintenance import backup_ledger, doctor, export_ledger, rebuild_fts
from .knowledge import (
    add_correction,
    add_relationship,
    artifact_provenance,
    build_exact_duplicate_relationships,
    build_near_duplicate_relationships,
    evidence_coverage,
    link_artifact_input,
    list_corrections,
    list_relationships,
    list_taxonomies,
    list_workflows,
    register_taxonomy,
    register_workflow,
)
from .jobs import (
    cancel_job,
    create_evidence_job,
    import_external_results,
    job_details,
    list_policies,
    list_providers,
    recover_expired_leases,
    register_policy,
    register_provider,
    run_job,
    set_provider_enabled,
)
from .evaluation import (
    add_eval_annotation,
    create_eval_set,
    eval_set_details,
    evaluation_report,
    import_eval_results,
    list_eval_sets,
    list_model_releases,
    register_model_release,
    run_evaluation,
    provider_benchmark,
)
from .eval_manifests import import_retrieval_manifest
from .specs import compile_organization_spec, list_rules, parse_query_dsl, run_query_spec, save_rule, shadow_rule
from .plans import (
    apply_proposal,
    create_approval,
    create_proposal,
    preflight,
    proposal_details,
    transaction_recovery,
    undo_transaction,
)
from .pipeline import baseline_index, pipeline_run_details
from .runs import run_spec
from .cases import (
    CASE_STATUSES,
    LINK_TARGET_TABLES,
    case_details,
    case_summary,
    create_case,
    link_case_object,
    preview_root,
    resume_case,
)
from .reviews import create_review_item, decide_review_item, review_inbox
from .outcomes import case_outcomes, record_case_outcome
from .invalidation import impact_report, recompute_impact
from .scanner import (
    HYDRATION_POLICIES,
    exact_duplicate_groups,
    hash_files,
    recover_expired_scans,
    register_root,
    scan_root,
)
from .search import create_selection, resolve_root_id, search_files, selection_details
from .util import canonical_json
from .util import utc_now
from .vectors import vector_search
from .summaries import (
    bootstrap_summary,
    directory_tree_summary,
    duplicate_summary,
    evidence_summary,
    format_compact_table,
    job_summary,
    query_summary,
    selection_summary,
)
from .clusters import (
    cluster_compare,
    cluster_selection,
    cluster_show,
    cluster_summary,
    import_cluster_interpretation,
    import_cluster_revision,
    run_cluster,
)


def _emit(value: Any) -> None:
    if isinstance(value, str):
        print(value)
    else:
        print(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))


def _ledger(args: argparse.Namespace) -> Ledger:
    settings = load_settings(args.state_dir)
    return Ledger(settings.database_path)


def _add_global(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--state-dir",
        help="Ledger directory (default: PFI_STATE_DIR or ~/Library/Application Support/PersonalFileIntelligenceKit)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pfi", description="Persistent local file evidence and organization CLI")
    _add_global(parser)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="Create or migrate the ledger")
    bootstrap = commands.add_parser("bootstrap", help="Load the bundled workflows, taxonomy, providers, and default policy")
    bootstrap.add_argument("--compact", action="store_true", help="Return a cursor-paged registration summary")
    bootstrap.add_argument("--cursor", help="Continue a compact bootstrap summary")
    bootstrap.add_argument("--limit", type=int, default=50, help="Compact summary rows (1-200)")
    bootstrap.add_argument("--max-bytes", type=int, default=131072, help="Compact summary byte ceiling (4096-1048576)")

    commands.add_parser("status", help="Summarize ledger contents and recent state")

    schema = commands.add_parser("schema", help="Show schema version and migration history")
    schema.set_defaults(action="show")

    doctor_command = commands.add_parser("doctor", help="Run ledger and filesystem consistency diagnostics")
    doctor_command.add_argument("--no-paths", action="store_true", help="Skip live filesystem path verification")

    backup = commands.add_parser("ledger-backup", help="Create a non-overwriting verified SQLite backup")
    backup.add_argument("destination", nargs="?")

    export = commands.add_parser("ledger-export", help="Export portable non-vector ledger JSON")
    export.add_argument("destination")

    commands.add_parser("rebuild-fts", help="Rebuild the derived FTS index from catalog and text evidence")

    roots = commands.add_parser("roots", help="List registered roots")
    roots.set_defaults(action="list")

    add_root = commands.add_parser("root-add", help="Register a selected directory")
    add_root.add_argument("path")

    scan = commands.add_parser("scan", help="Incrementally inventory a selected directory")
    scan.add_argument("path")
    scan.add_argument("--hash", action="store_true", dest="hash_all")
    scan.add_argument("--include-hidden", action="store_true")
    scan.add_argument(
        "--hydration-policy", choices=sorted(HYDRATION_POLICIES), default="local_only"
    )
    scan.add_argument("--audit-rehash", type=int, default=0, dest="audit_rehash_limit")
    scan.add_argument("--batch-size", type=int, default=250)

    tree = commands.add_parser("tree", help="Display hierarchical directory tree and rollups")
    tree.add_argument("root", nargs="?", help="Root directory path or root_id")
    tree.add_argument("--path", help="Relative subpath to zoom into")
    tree.add_argument("--depth", type=int, default=None, help="Maximum traversal depth relative to target")
    tree.add_argument("--compact", action="store_true", help="Format tree in compact single-line mode")
    tree.add_argument("--max-bytes", type=int, default=32768, help="Output byte ceiling (default: 32768)")
    tree.add_argument("--json", action="store_true", help="Output summary envelope as JSON")

    scan_recover = commands.add_parser(
        "scan-recover", help="Mark expired running scans failed while retaining checkpoints"
    )
    scan_recover.add_argument("--root")

    index = commands.add_parser(
        "index", help="Run or resume the durable bounded baseline index"
    )
    index.add_argument("path", nargs="?")
    index.add_argument("--resume", dest="resume_run_id")
    index.add_argument("--include-hidden", action="store_true")
    index.add_argument(
        "--hydration-policy", choices=sorted(HYDRATION_POLICIES), default="local_only"
    )
    index.add_argument("--audit-rehash", type=int, default=0, dest="audit_rehash_limit")
    index.add_argument("--catalog-batch-size", type=int, default=250)
    index.add_argument("--hash-page-size", type=int, default=250)
    index.add_argument("--worker-id", default="pfi-baseline")
    index.add_argument("--lease-seconds", type=int, default=300)
    index.add_argument("--phash-distance", type=int, default=10)
    index.add_argument("--dhash-distance", type=int, default=10)
    index.add_argument("--max-near-files", type=int, default=10_000)
    index.add_argument("--max-pairwise-comparisons", type=int, default=2_000_000)
    index.add_argument("--max-media-items", type=int, default=5_000)
    index.add_argument(
        "--resource-profile", choices=["interactive", "balanced", "overnight"],
        default="balanced",
    )

    run_show = commands.add_parser("run-show", help="Inspect a durable pipeline run")
    run_show.add_argument("run_id")
    run_show.add_argument("--attempt-limit", type=int, default=100)

    run_spec_command = commands.add_parser(
        "runspec-run", help="Compile and run a bounded multi-root agent RunSpec"
    )
    run_spec_command.add_argument("spec", nargs="?")
    run_spec_command.add_argument("--resume", dest="resume_run_id")
    run_spec_command.add_argument("--worker-id", default="pfi-runspec")

    case_preview = commands.add_parser(
        "case-root-preview",
        help="Observe a directory tree before admission; register, index, and mutate nothing",
    )
    case_preview.add_argument("path")
    case_preview.add_argument("--max-entries", type=int, default=20000, help="Entry ceiling (1-100000)")
    case_preview.add_argument("--max-depth", type=int, default=32, help="Depth ceiling (1-64)")
    case_preview.add_argument("--include-hidden", action="store_true")

    case_create = commands.add_parser(
        "case-create",
        help="Create a durable Case v1 envelope from a CaseSpec",
        description=(
            "Create a CaseSpec v1 JSON file recording the owner objective, operating\n"
            "mode, constraints, and proposed roots. A checked-in example is in\n"
            "examples/cases/example.case-spec.v1.json; see\n"
            "src/pfi/schemas/case-spec.v1.json for the complete schema."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    case_create.add_argument("spec", help="CaseSpec v1 JSON (see examples/cases/)")

    case_show = commands.add_parser("case-show", help="Inspect a case envelope, links, and append-only events")
    case_show.add_argument("case_id")
    case_show.add_argument("--cursor")
    case_show.add_argument("--limit", type=int, default=50)
    case_show.add_argument("--max-bytes", type=int, default=131072)

    case_summary_command = commands.add_parser("case-summary", help="Return the compact bounded view of one case")
    case_summary_command.add_argument("case_id")
    case_summary_command.add_argument("--cursor")
    case_summary_command.add_argument("--limit", type=int, default=25)
    case_summary_command.add_argument("--max-bytes", type=int, default=131072)

    case_link = commands.add_parser("case-link", help="Append one typed link from a case to an existing durable object")
    case_link.add_argument("case_id")
    case_link.add_argument("--type", required=True, dest="link_type", choices=sorted(LINK_TARGET_TABLES))
    case_link.add_argument("--target", required=True)
    case_link.add_argument("--actor", default="owner")
    case_link.add_argument("--note")

    case_resume = commands.add_parser("case-resume", help="Return bounded resume state for one case handle")
    case_resume.add_argument("case_id")
    case_resume.add_argument("--set-status", choices=list(CASE_STATUSES))
    case_resume.add_argument("--actor", default="owner")
    case_resume.add_argument("--max-bytes", type=int, default=131072)

    review_add = commands.add_parser("review-add", help="Append a typed, non-authorizing review item to a case")
    review_add.add_argument("case_id")
    review_add.add_argument("spec", help="ReviewItem v1 JSON")

    review_list = commands.add_parser("review-inbox", help="Return a bounded case-scoped typed review inbox")
    review_list.add_argument("case_id")
    review_list.add_argument("--include-terminal", action="store_true")
    review_list.add_argument("--cursor")
    review_list.add_argument("--limit", type=int, default=25)
    review_list.add_argument("--max-bytes", type=int, default=131072)

    review_decide = commands.add_parser("review-decide", help="Append an attributable, non-authorizing review decision")
    review_decide.add_argument("review_item_id")
    review_decide.add_argument("spec", help="ReviewDecision v1 JSON")

    outcome_add = commands.add_parser("case-outcome-add", help="Append a bounded non-authorizing case outcome receipt")
    outcome_add.add_argument("case_id")
    outcome_add.add_argument("spec", help="CaseOutcome v1 JSON")

    outcome_list = commands.add_parser("case-outcomes", help="Return bounded case outcome and impact receipts")
    outcome_list.add_argument("case_id")
    outcome_list.add_argument("--cursor")
    outcome_list.add_argument("--limit", type=int, default=25)
    outcome_list.add_argument("--max-bytes", type=int, default=131072)

    impact = commands.add_parser(
        "impact-report",
        help="Read-only selective stale/current report for changed source or evidence handles",
    )
    impact.add_argument("--file", dest="file_ids", action="append", default=[])
    impact.add_argument("--artifact", dest="artifact_ids", action="append", default=[])
    impact.add_argument("--limit", type=int, default=100)

    recompute = commands.add_parser(
        "impact-recompute",
        help="Explicitly refresh exactly one stale derived view; never walks dependents",
    )
    recompute.add_argument("kind", choices=["selection", "cluster-run", "rule", "proposal"])
    recompute.add_argument("handle")

    summary = commands.add_parser("summary", help="Return a bounded agent-facing ledger summary")
    summary.add_argument("kind", choices=["job", "selection", "duplicates", "evidence"])
    summary.add_argument("identifier", nargs="?")
    summary.add_argument("--root")
    summary.add_argument("--version")
    summary.add_argument("--selection")
    summary.add_argument("--cursor")
    summary.add_argument("--limit", type=int, default=50)
    summary.add_argument("--max-bytes", type=int, default=131072)

    capabilities_command = commands.add_parser(
        "capabilities",
        help="Agent-facing registry of operations and intent readiness",
    )
    capabilities_command.add_argument("--intent", help="Restrict intent readiness to one intent")
    capabilities_command.add_argument("--format", choices=["agent"], default="agent", help="Output format (only agent)")
    capabilities_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_CONTEXT_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    capabilities_command.set_defaults(agent_output=True)

    context_command = commands.add_parser(
        "context",
        help="Bounded agent context envelope for one case",
    )
    context_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    context_command.add_argument("--intent", help="One of: organize, enrich, cluster, search")
    context_command.add_argument("--cursor", help="Continue a prior context decisions page")
    context_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_CONTEXT_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    context_command.set_defaults(agent_output=True)

    explain_command = commands.add_parser(
        "explain",
        help="Explain one stable PFI_* error code",
    )
    explain_command.add_argument("code", help="Error code such as PFI_OUTPUT_TOO_LARGE")
    explain_command.add_argument("--format", choices=["agent"], default="agent", help="Output format (only agent)")
    explain_command.set_defaults(agent_output=True)

    start_command = commands.add_parser(
        "start",
        help="Task facade: create or resume the durable case for one bounded root",
        description=(
            "Register, preview, and case-link one root without scanning content.\n"
            "Reuses the non-terminal case that already proposed this canonical root\n"
            "(idempotent); otherwise --objective is required to mint a new case.\n"
            "Symlinks are never cataloged or followed by any task verb."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    start_command.add_argument("path", help="Bounded root directory to organize")
    start_command.add_argument("--objective", help="Owner objective recorded on case creation")
    start_command.add_argument("--case", dest="case_id", help="Resume this exact case handle")
    start_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    start_command.set_defaults(agent_output=True)

    inspect_command = commands.add_parser(
        "inspect",
        help="Task facade: bounded baseline index work for the case roots",
        description=(
            "Runs or resumes the same durable baseline-index machinery as\n"
            "pfi index (a complete case-linked run is reused, an incomplete one is\n"
            "resumed), then reports a compact inventory summary. Hydration stays\n"
            "local/read-only: iCloud placeholders are recorded, never downloaded."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    inspect_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    inspect_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    inspect_command.set_defaults(agent_output=True)

    find_command = commands.add_parser(
        "find",
        help="Task facade: durable bounded selection of redundant exact duplicates",
        description=(
            "Verifies identity only where needed (probe-colliding or unhashed\n"
            "files; lone probes stay probes and are excluded), groups by verified\n"
            "SHA-256, and selects only the redundant copies. Keeper policy: per\n"
            "group the member with the fewest relative-path segments wins, ties\n"
            "break lexicographically. Placeholders and symlinks are always\n"
            "excluded. Only --duplicates is supported in this build."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    find_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    find_command.add_argument(
        "--duplicates", action="store_true",
        help="Select redundant exact-duplicate copies (the only supported mode)",
    )
    find_command.add_argument("--subtree", help="Root-relative subtree prefix filter")
    find_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    find_command.set_defaults(agent_output=True)

    enrich_command = commands.add_parser(
        "enrich",
        help="Task facade: run bounded providers (not yet supported)",
    )
    enrich_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    enrich_command.set_defaults(agent_output=True)

    organize_command = commands.add_parser(
        "organize",
        help="Task facade: compile the shadow organization proposal for the find selection",
        description=(
            "Always compiles and persists a proposal; it never mutates files\n"
            "(--preview is accepted and is effectively the only mode).\n"
            "--structure preserve (default) keeps each file's path relative to\n"
            "the find subtree; --structure flatten lands basename-only with\n"
            "deterministic 'name (2).ext' collision suffixes bound into the plan\n"
            "hash. Files inside macOS packages (.app and friends) are refused as\n"
            "a coded package-protection error. Move destinations may be inside\n"
            "or outside the root; trash uses the native macOS Trash."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    organize_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    organize_command.add_argument(
        "--effect", choices=["trash", "move"], default="trash",
        help="Planned effect (default: trash via native macOS Trash)",
    )
    organize_command.add_argument(
        "--destination",
        help="Move destination directory (absolute, or relative to the case root)",
    )
    organize_command.add_argument(
        "--structure", choices=["preserve", "flatten"], default="preserve",
        help="Destination naming structure (default: preserve)",
    )
    organize_command.add_argument("--subtree", help="Structure base for preserve (defaults to the find subtree)")
    organize_command.add_argument(
        "--preview", action="store_true",
        help="Accepted for explicitness; organize is always preview-only",
    )
    organize_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    organize_command.set_defaults(agent_output=True)

    review_command = commands.add_parser(
        "review",
        help="Task facade: live preflight, consequences, and the exact plan hash",
        description=(
            "Read-only live preflight of the case's latest proposal: per-effect\n"
            "totals, destination samples, warnings (source changed, collisions,\n"
            "co-movement notes, package protection), unresolved case review\n"
            "items, the EXACT plan hash, and the apply command to approve it.\n"
            "Preflight failures appear as warnings; apply is withheld."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    review_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    review_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    review_command.set_defaults(agent_output=True)

    apply_command = commands.add_parser(
        "apply",
        help="Task facade: apply the exact owner-approved plan hash",
        description=(
            "The invocation with the exact plan hash IS the owner approval act:\n"
            "a single-use capability is minted through the existing approval\n"
            "mechanism bound to that hash, effects, actor, and expiration, then\n"
            "the live preflight re-runs before the journaled mutation. A hash\n"
            "mismatch mints nothing and mutates nothing."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    apply_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    apply_command.add_argument(
        "--approved-plan", required=True, dest="approved_plan",
        help="Exact plan hash from pfi review",
    )
    apply_command.add_argument("--actor", required=True, help="Owner approving the mutation")
    apply_command.add_argument("--trash-dir", help="Override the native macOS Trash destination")
    apply_command.add_argument(
        "--expires-minutes", type=int, default=30,
        help="Capability expiration in minutes (1-1440, default 30)",
    )
    apply_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    apply_command.set_defaults(agent_output=True)

    verify_command = commands.add_parser(
        "verify",
        help="Task facade: validate the applied transaction (read-only)",
        description=(
            "Checks the journal, that moved/trashed sources are gone, and that\n"
            "destinations exist with matching sizes; --deep re-hashes destination\n"
            "bytes against the plan expectations."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    verify_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    verify_command.add_argument("--deep", action="store_true", help="Re-hash destination bytes")
    verify_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    verify_command.set_defaults(agent_output=True)

    undo_command = commands.add_parser(
        "undo",
        help="Task facade: journaled reverse of a case transaction",
        description=(
            "Reverses the latest (or --transaction) case-linked transaction via\n"
            "the existing journal-based undo. --approve mirrors the explicit\n"
            "owner act of transaction-undo."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    undo_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    undo_command.add_argument("--transaction", dest="transaction_id", help="Transaction to undo (default: latest case-linked)")
    undo_command.add_argument(
        "--approve", action="store_true",
        help="Explicit owner approval of the reversal",
    )
    undo_command.add_argument("--actor", default="owner", help="Actor recorded on the undo")
    undo_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    undo_command.set_defaults(agent_output=True)

    resume_command = commands.add_parser(
        "resume",
        help="Task facade: cold-resume continuation state for one case",
    )
    resume_command.add_argument("--case", required=True, dest="case_id", help="Case handle")
    resume_command.add_argument("--actor", default="owner", help="Actor recorded on the resume event")
    resume_command.add_argument(
        "--max-bytes", type=int, default=DEFAULT_TASK_MAX_BYTES,
        help="Output byte ceiling (4096-1048576)",
    )
    resume_command.set_defaults(agent_output=True)

    hash_command = commands.add_parser("hash", help="Hash active files that lack content identity")
    hash_command.add_argument("--root")
    hash_command.add_argument("--limit", type=int)
    hash_command.add_argument("--page-size", type=int, default=250)
    hash_command.add_argument(
        "--hydration-policy", choices=sorted(HYDRATION_POLICIES), default="local_only"
    )
    hash_command.add_argument("--audit-rehash", type=int, default=0, dest="audit_rehash_limit")

    duplicates = commands.add_parser("duplicates", help="Report exact duplicate groups from SHA-256 identity")
    duplicates.add_argument("--root")
    duplicates.add_argument("--limit", type=int, default=100)

    extract = commands.add_parser("extract-text", help="Persist text evidence and update full-text search")
    extract.add_argument("--selection")
    extract.add_argument("--root")
    extract.add_argument("--limit", type=int)

    search = commands.add_parser("search", help="Lexical/path search over the maintained ledger")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--root")
    search.add_argument("--ext", action="append", default=[])
    search.add_argument("--limit", type=int, default=100)
    search.add_argument("--save-selection", action="store_true")

    semantic = commands.add_parser("semantic-search", help="Brute-force semantic search over stored text vectors")
    semantic.add_argument("query")
    semantic.add_argument("--model", required=True)
    semantic.add_argument("--device", default="mps")
    semantic.add_argument("--root")
    semantic.add_argument("--limit", type=int, default=25)
    semantic.add_argument("--save-selection", action="store_true")

    vector = commands.add_parser("vector-search", help="Search artifact-bound vectors with a pinned model release")
    vector.add_argument("query")
    vector.add_argument("--release", required=True)
    vector.add_argument(
        "--kind", required=True,
        choices=["embedding.text", "embedding.text.segment", "embedding.visual"],
    )
    vector.add_argument("--root")
    vector.add_argument("--limit", type=int, default=25)
    vector.add_argument("--save-selection", action="store_true")

    select = commands.add_parser("selection-create", help="Save an immutable selection from explicit file IDs")
    select.add_argument("file_ids", nargs="+")
    select.add_argument("--root")
    select.add_argument("--reason", default="explicit agent selection")

    selection_show = commands.add_parser("selection-show", help="Inspect a saved selection")
    selection_show.add_argument("selection_id")

    evidence_import = commands.add_parser("evidence-import", help="Import versioned external-agent/model JSONL evidence")
    evidence_import.add_argument("jsonl")

    evidence_list = commands.add_parser("evidence-list", help="Inspect persisted evidence for one file")
    evidence_list.add_argument("file_id")

    evidence_query = commands.add_parser("evidence-query", help="Query the latest evidence of one kind per file")
    evidence_query.add_argument("--kind", required=True)
    evidence_query.add_argument("--root")
    evidence_query.add_argument("--decision")
    evidence_query.add_argument("--provider")
    evidence_query.add_argument("--minimum-confidence", type=float)
    evidence_query.add_argument("--limit", type=int, default=200)
    evidence_query.add_argument("--save-selection", action="store_true")

    workflow_load = commands.add_parser("workflow-load", help="Register versioned evidence requirements from JSON")
    workflow_load.add_argument("spec")

    commands.add_parser("workflows", help="List registered evidence workflows")

    coverage = commands.add_parser("evidence-coverage", help="Evaluate evidence readiness and exact unmet needs")
    coverage.add_argument("workflow")
    coverage.add_argument("--version")
    coverage.add_argument("--selection")
    coverage.add_argument("--root")
    coverage.add_argument("--compact", action="store_true", help="Return bounded unmet-need rows instead of every file")
    coverage.add_argument("--cursor", help="Continue compact unmet-need rows")
    coverage.add_argument("--limit", type=int, default=25, help="Compact summary rows (1-100)")
    coverage.add_argument("--max-bytes", type=int, default=131072, help="Compact summary byte ceiling (4096-1048576)")

    correction_add = commands.add_parser("correction-add", help="Add an authoritative user correction without deleting evidence")
    correction_add.add_argument("file_id")
    correction_add.add_argument("--kind", required=True)
    correction_add.add_argument("--value-json", required=True)
    correction_add.add_argument("--reason", required=True)
    correction_add.add_argument("--actor", default="human")

    correction_list = commands.add_parser("corrections", help="List correction history for one file")
    correction_list.add_argument("file_id")

    taxonomy_load = commands.add_parser("taxonomy-load", help="Register an immutable versioned taxonomy from JSON")
    taxonomy_load.add_argument("spec")
    commands.add_parser("taxonomies", help="List registered taxonomies")

    relationship_add = commands.add_parser("relationship-add", help="Add a typed evidence-backed file relationship from JSON")
    relationship_add.add_argument("spec")
    relationship_list = commands.add_parser("relationships", help="List relationships touching one file")
    relationship_list.add_argument("file_id")
    exact_relationships = commands.add_parser("relationships-build-exact", help="Materialize exact SHA-256 duplicate relationships")
    exact_relationships.add_argument("--root")
    near_relationships = commands.add_parser("relationships-build-near", help="Materialize inferred near-visual duplicates from current perceptual hashes")
    near_relationships.add_argument("--root")
    near_relationships.add_argument("--phash-distance", type=int, default=10)
    near_relationships.add_argument("--dhash-distance", type=int, default=10)
    near_relationships.add_argument("--max-files", type=int, default=10_000)
    near_relationships.add_argument("--max-pairwise-comparisons", type=int, default=2_000_000)

    provenance_link = commands.add_parser("provenance-link", help="Link an artifact to a file or artifact input")
    provenance_link.add_argument("artifact_id")
    provenance_link.add_argument("--role", required=True)
    provenance_link.add_argument("--input-artifact")
    provenance_link.add_argument("--input-file")
    provenance_link.add_argument("--input-hash")
    provenance_show = commands.add_parser("provenance-show", help="Inspect direct inputs for an artifact")
    provenance_show.add_argument("artifact_id")

    provider_load = commands.add_parser("provider-load", help="Register or update a local evidence provider")
    provider_load.add_argument("spec")
    commands.add_parser("providers", help="List evidence providers and capabilities")
    provider_enable = commands.add_parser("provider-enable", help="Explicitly arm one registered provider")
    provider_enable.add_argument("provider_id")
    provider_enable.add_argument("--disable", action="store_true", help="Disarm instead of arm")
    policy_load = commands.add_parser("policy-load", help="Register an immutable escalation policy")
    policy_load.add_argument("spec")
    commands.add_parser("policies", help="List escalation policies")

    release_load = commands.add_parser("release-register", help="Register an immutable provider/model release")
    release_load.add_argument("spec")
    commands.add_parser("releases", help="List pinned model releases")
    eval_create = commands.add_parser("eval-create", help="Create an immutable hash-pinned evaluation set")
    eval_create.add_argument("spec")
    eval_manifest = commands.add_parser(
        "eval-import-manifest",
        help="Resolve a root-relative retrieval manifest into a hash-pinned evaluation set",
    )
    eval_manifest.add_argument("manifest")
    eval_manifest.add_argument("--root", required=True)
    commands.add_parser("eval-sets", help="List evaluation sets")
    eval_show = commands.add_parser("eval-show", help="Inspect an evaluation set and ground truth")
    eval_show.add_argument("eval_set")
    eval_annotate = commands.add_parser("eval-annotate", help="Supersede one evaluation ground-truth annotation")
    eval_annotate.add_argument("eval_item_id")
    eval_annotate.add_argument("--value-json", required=True)
    eval_annotate.add_argument("--kind", default="ground-truth")
    eval_annotate.add_argument("--actor", default="human")
    eval_annotate.add_argument("--reason", required=True)
    eval_run = commands.add_parser("eval-run", help="Benchmark a pinned model release on an evaluation set")
    eval_run.add_argument("eval_set")
    eval_run.add_argument("--release", required=True)
    eval_run.add_argument("--split")
    eval_run.add_argument(
        "--resource-profile", choices=["interactive", "balanced", "overnight"],
        default="balanced",
    )
    eval_run.add_argument("--allow-cloud-text", action="store_true", help="Allow explicit bounded cloud-text provider calls")
    eval_import = commands.add_parser("eval-result-import", help="Import external-agent evaluation JSONL")
    eval_import.add_argument("jsonl")
    eval_report = commands.add_parser("eval-report", help="Persist and emit an evaluation report")
    eval_report.add_argument("eval_run_id")
    eval_report.add_argument("--markdown")
    benchmark = commands.add_parser("provider-benchmark", help="Run one evaluation set across pinned releases without auto-selecting a winner")
    benchmark.add_argument("eval_set")
    benchmark.add_argument("--release", action="append", required=True)
    benchmark.add_argument("--split")
    benchmark.add_argument("--repeat", type=int, default=1)
    benchmark.add_argument("--markdown")
    benchmark.add_argument(
        "--resource-profile", choices=["interactive", "balanced", "overnight"],
        default="balanced",
    )
    benchmark.add_argument("--allow-cloud-text", action="store_true", help="Allow explicit bounded cloud-text provider calls")
    benchmark.add_argument("--max-total-cost-usd", type=float, help="Hard public-cloud evaluation ceiling, at most 3.00")

    job_create = commands.add_parser("job-create", help="Create resumable work for unmet workflow evidence")
    job_create.add_argument("workflow")
    job_create.add_argument("--policy", required=True)
    job_create.add_argument("--version")
    job_create.add_argument("--selection")
    job_create.add_argument("--root")
    job_run = commands.add_parser("job-run", help="Run or resume pending job items")
    job_run.add_argument("job_id")
    job_run.add_argument("--worker-id", default="pfi-cli")
    job_run.add_argument("--limit", type=int)
    job_run.add_argument("--lease-seconds", type=int, default=300)
    job_run.add_argument(
        "--resource-profile", choices=["interactive", "balanced", "overnight"],
        default="balanced",
    )
    job_run.add_argument("--allow-cloud-text", action="store_true", help="Allow explicit bounded cloud-text provider calls")
    job_show = commands.add_parser("job-show", help="Inspect a job and all item states")
    job_show.add_argument("job_id")
    job_cancel = commands.add_parser("job-cancel", help="Cancel unfinished items in a job")
    job_cancel.add_argument("job_id")
    job_recover = commands.add_parser("job-recover-leases", help="Return expired running leases to the queue")
    job_recover.add_argument("--job")
    job_import = commands.add_parser("job-result-import", help="Import JSONL results for awaiting external-agent items")
    job_import.add_argument("jsonl")

    query_run = commands.add_parser("query-run", help="Compile a typed QuerySpec into a reusable immutable selection")
    query_run.add_argument("spec")
    query_run.add_argument("--compact", action="store_true", help="Return a bounded selection page, not a full manifest")
    query_run.add_argument("--cursor", help="Continue compact selection rows")
    query_run.add_argument("--limit", type=int, default=50, help="Compact summary rows (1-200)")
    query_run.add_argument("--max-bytes", type=int, default=131072, help="Compact summary byte ceiling (4096-1048576)")

    query_cmd = commands.add_parser("query", help="Query files using concise micro-DSL syntax")
    query_cmd.add_argument("expression", help="DSL query expression (e.g. 'ext:pdf size:>1M')")
    query_cmd.add_argument("--format", choices=["compact-table", "json"], default="compact-table", help="Output format (default: compact-table)")
    query_cmd.add_argument("--limit", type=int, default=50, help="Maximum number of matches")
    query_cmd.add_argument("--root", help="Root directory path or root_id")
    query_cmd.add_argument("--max-bytes", type=int, default=32768, help="Byte ceiling for compact table")

    cluster_run = commands.add_parser(
        "cluster-run", help="Run bounded immutable clustering over one saved selection",
        description=(
            "Run a ClusterSpec v1 JSON file. Checked-in, contract-valid starting points are in\n"
            "examples/clustering/: exact-duplicates, near-duplicates, vector-broad,\n"
            "vector-balanced, vector-fine, text-segment, visual, and late-fusion.\n"
            "Replace only the documented selection_id and pinned release_id placeholders;\n"
            "see src/pfi/schemas/cluster-spec.v1.json for the complete schema."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cluster_run.add_argument("spec", help="ClusterSpec v1 JSON (see examples/clustering/)")
    cluster_compare_command = commands.add_parser("cluster-compare", help="Compare a bounded compatible set of ClusterSpecs")
    cluster_compare_command.add_argument("spec")
    cluster_summary_command = commands.add_parser("cluster-summary", help="Return bounded group summaries for one cluster run")
    cluster_summary_command.add_argument("cluster_run_id")
    cluster_summary_command.add_argument("--cursor")
    cluster_summary_command.add_argument("--limit", type=int, default=25)
    cluster_summary_command.add_argument("--max-bytes", type=int, default=131072)
    cluster_show_command = commands.add_parser("cluster-show", help="Inspect a cluster run or one group with bounded members")
    cluster_show_command.add_argument("cluster_run_id")
    cluster_show_command.add_argument("--group", dest="cluster_group_id")
    cluster_show_command.add_argument("--cursor")
    cluster_show_command.add_argument("--limit", type=int, default=50)
    cluster_show_command.add_argument("--max-bytes", type=int, default=131072)
    cluster_interpretation = commands.add_parser("cluster-interpretation-import", help="Append a versioned agent or owner cluster interpretation")
    cluster_interpretation.add_argument("spec")
    cluster_revision = commands.add_parser("cluster-revision-import", help="Append an immutable cluster revision or reweighted rerun")
    cluster_revision.add_argument("spec")
    cluster_selection_command = commands.add_parser("cluster-selection", help="Compile cluster groups, ambiguity, or noise into an immutable file selection")
    cluster_selection_command.add_argument("cluster_run_id")
    cluster_selection_command.add_argument("--group", dest="group_ids", action="append")
    cluster_selection_command.add_argument("--mode", choices=["groups", "ambiguous", "noise"], default="groups")
    cluster_selection_command.add_argument("--limit", type=int, default=5000)
    organization_compile = commands.add_parser("organization-compile", help="Compile typed organization rules into an exact proposal")
    organization_compile.add_argument("spec")
    organization_compile.add_argument("--shadow", action="store_true", help="Return the plan without persisting a proposal")
    rule_save = commands.add_parser("rule-save", help="Save an immutable versioned query and organization rule")
    rule_save.add_argument("spec")
    commands.add_parser("rules", help="List saved rules")
    rule_shadow = commands.add_parser("rule-shadow", help="Evaluate a saved rule without filesystem mutation and diff the prior run")
    rule_shadow.add_argument("rule")

    review = commands.add_parser("review-export", help="Export bounded JSONL records for an external agent or VLM")
    review.add_argument("selection_id")
    review.add_argument("--kind", required=True)
    review.add_argument("--limit", type=int, default=50)

    embeddings = commands.add_parser("embed-text", help="Create optional local text embeddings")
    embeddings.add_argument("--model", required=True)
    embeddings.add_argument("--device", default="mps")
    embeddings.add_argument("--selection")
    embeddings.add_argument("--root")
    embeddings.add_argument("--limit", type=int)

    sensitive = commands.add_parser("classify-sensitive", help="Run a configured multi-tier image-safety pipeline")
    sensitive.add_argument("selection_id")
    sensitive.add_argument("--config", required=True)

    proposal_create = commands.add_parser("proposal-create", help="Create a plan from a JSON specification")
    proposal_create.add_argument("spec")

    proposal_show = commands.add_parser("proposal-show", help="Inspect a proposal and its exact plan")
    proposal_show.add_argument("proposal_id")

    proposal_preflight = commands.add_parser("proposal-preflight", help="Revalidate a proposal without mutation")
    proposal_preflight.add_argument("proposal_id")
    proposal_preflight.add_argument("--allow-unpaired", action="store_true")
    proposal_preflight.add_argument("--trash-dir")

    approval_create = commands.add_parser("approval-create", help="Persist a time- and scope-bounded capability for an exact reviewed plan")
    approval_create.add_argument("proposal_id")
    approval_create.add_argument("--plan-hash", required=True)
    approval_create.add_argument("--effect", action="append", required=True, choices=["move", "copy", "quarantine", "trash"])
    approval_create.add_argument("--actor", default="human")
    approval_create.add_argument("--expires-minutes", type=int, default=30)
    approval_create.add_argument("--max-items", type=int)
    approval_create.add_argument("--max-bytes", type=int)
    approvals = commands.add_parser("approvals", help="List recent persisted capabilities")
    approvals.add_argument("--limit", type=int, default=50)

    proposal_apply = commands.add_parser("proposal-apply", help="Apply a preflighted proposal with a persisted exact capability")
    proposal_apply.add_argument("proposal_id")
    proposal_apply.add_argument("--approval", required=True, dest="approval_id")
    proposal_apply.add_argument("--actor", default="human")
    proposal_apply.add_argument("--trash-dir")

    undo = commands.add_parser("transaction-undo", help="Undo an unchanged completed transaction")
    undo.add_argument("transaction_id")
    undo.add_argument("--approve", required=True)
    undo.add_argument("--actor", default="human")

    recovery = commands.add_parser("transaction-recovery", help="Inspect partial transaction state and safe recovery choices")
    recovery.add_argument("transaction_id")
    commands.add_parser("locks", help="List active root mutation locks")
    quarantine_list = commands.add_parser("quarantine", help="List quarantine entries without changing them")
    quarantine_list.add_argument("--limit", type=int, default=100)

    jobs = commands.add_parser("jobs", help="List recent persisted jobs")
    jobs.add_argument("--limit", type=int, default=25)

    transactions = commands.add_parser("transactions", help="List recent transactions")
    transactions.add_argument("--limit", type=int, default=25)
    return parser


def dispatch(args: argparse.Namespace) -> Any:
    settings = load_settings(args.state_dir)
    agent_gated = AGENT_COMMANDS + TASK_COMMANDS
    if args.command in agent_gated and not settings.database_path.exists():
        raise PFIError("PFI_NOT_INITIALIZED", message="state directory has no initialized ledger")
    with Ledger(settings.database_path) as ledger:
        if args.command == "init":
            settings.quarantine_dir.mkdir(parents=True, exist_ok=True)
            return {"schema_version": ledger.schema_version, "state_dir": str(settings.state_dir), "database": str(settings.database_path)}
        if args.command == "bootstrap":
            repository = Path(__file__).resolve().parents[2]
            loaded = {
                "workflows": [
                    register_workflow(ledger, path)
                    for path in sorted((repository / "config" / "workflows").glob("*.json"))
                ],
                "taxonomies": [
                    register_taxonomy(ledger, path)
                    for path in sorted((repository / "config" / "taxonomies").glob("*.json"))
                ],
                "providers": [
                    register_provider(ledger, path)
                    for path in sorted((repository / "config" / "providers").glob("*.json"))
                ],
                "policies": [
                    register_policy(ledger, path)
                    for path in sorted((repository / "config" / "policies").glob("*.json"))
                ],
                "model_releases": [
                    register_model_release(ledger, path)
                    for path in sorted((repository / "config" / "model-releases").glob("*.json"))
                ],
            }
            settings.quarantine_dir.mkdir(parents=True, exist_ok=True)
            if args.compact:
                return bootstrap_summary(
                    loaded, cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
                )
            return {"schema_version": ledger.schema_version, "state_dir": str(settings.state_dir), "loaded": loaded}
        if args.command == "status":
            counts = {
                table: ledger.connection.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]
                for table in (
                    "roots", "files", "content_objects", "artifacts", "vector_artifacts",
                    "providers", "model_releases", "eval_sets", "eval_runs", "jobs",
                    "pipeline_runs", "selections", "proposals", "transactions",
                    "cluster_runs", "cluster_groups", "cluster_interpretations", "cluster_revisions",
                    "cases", "case_roots", "case_links", "case_events",
                    "review_items", "review_decisions", "case_outcomes",
                )
            }
            active_files = ledger.connection.execute("SELECT COUNT(*) AS count FROM files WHERE status='active'").fetchone()["count"]
            return {"schema_version": ledger.schema_version, "database": str(settings.database_path), "counts": counts, "active_files": active_files}
        if args.command == "schema":
            rows = ledger.connection.execute(
                "SELECT * FROM schema_migrations ORDER BY version"
            ).fetchall()
            return {
                "schema_version": ledger.schema_version,
                "migrations": [dict(row) for row in rows],
            }
        if args.command == "doctor":
            return doctor(ledger, verify_paths=not args.no_paths)
        if args.command == "ledger-backup":
            destination = args.destination
            if destination is None:
                stamp = utc_now().replace(":", "").replace("-", "").replace("+", "_").replace(".", "_")
                destination = str(settings.backups_dir / f"ledger-{stamp}.sqlite3")
            return backup_ledger(ledger, destination)
        if args.command == "ledger-export":
            return export_ledger(ledger, args.destination)
        if args.command == "rebuild-fts":
            return rebuild_fts(ledger)
        if args.command == "roots":
            return {"roots": [dict(row) for row in ledger.connection.execute("SELECT * FROM roots ORDER BY path")]}
        if args.command == "root-add":
            return register_root(ledger, args.path)
        if args.command == "scan":
            return scan_root(
                ledger,
                args.path,
                hash_all=args.hash_all,
                include_hidden=args.include_hidden,
                hydration_policy=args.hydration_policy,
                audit_rehash_limit=args.audit_rehash_limit,
                batch_size=args.batch_size,
            )
        if args.command == "tree":
            root_id = resolve_root_id(ledger, args.root)
            if root_id is None:
                first_root = ledger.connection.execute(
                    "SELECT root_id FROM roots ORDER BY created_at LIMIT 1"
                ).fetchone()
                if not first_root:
                    raise ValueError("No roots registered in ledger. Register a root first.")
                root_id = first_root["root_id"]
            res = directory_tree_summary(
                ledger,
                root_id,
                path=args.path,
                depth=args.depth,
                compact=args.compact,
                max_bytes=args.max_bytes,
            )
            if getattr(args, "json", False):
                return res
            return res["rendered"]
        if args.command == "scan-recover":
            return {
                "recovered_count": recover_expired_scans(
                    ledger, root_id=resolve_root_id(ledger, args.root)
                )
            }
        if args.command == "index":
            return baseline_index(
                ledger,
                args.path,
                resume_run_id=args.resume_run_id,
                include_hidden=args.include_hidden,
                hydration_policy=args.hydration_policy,
                audit_rehash_limit=args.audit_rehash_limit,
                catalog_batch_size=args.catalog_batch_size,
                hash_page_size=args.hash_page_size,
                worker_id=args.worker_id,
                lease_seconds=args.lease_seconds,
                phash_distance=args.phash_distance,
                dhash_distance=args.dhash_distance,
                max_near_files=args.max_near_files,
                max_pairwise_comparisons=args.max_pairwise_comparisons,
                max_media_items=args.max_media_items,
                resource_profile=args.resource_profile,
            )
        if args.command == "run-show":
            return pipeline_run_details(
                ledger, args.run_id, attempt_limit=args.attempt_limit
            )
        if args.command == "runspec-run":
            return run_spec(
                ledger, args.spec, resume_run_id=args.resume_run_id, worker_id=args.worker_id
            )
        if args.command == "case-root-preview":
            return preview_root(
                args.path, max_entries=args.max_entries, max_depth=args.max_depth,
                include_hidden=args.include_hidden,
            )
        if args.command == "case-create":
            return create_case(ledger, args.spec)
        if args.command == "case-show":
            return case_details(
                ledger, args.case_id, cursor=args.cursor, limit=args.limit,
                max_bytes=args.max_bytes,
            )
        if args.command == "case-summary":
            return case_summary(
                ledger, args.case_id, cursor=args.cursor, limit=args.limit,
                max_bytes=args.max_bytes,
            )
        if args.command == "case-link":
            return link_case_object(
                ledger, args.case_id, link_type=args.link_type, target_id=args.target,
                actor=args.actor, note=args.note,
            )
        if args.command == "case-resume":
            return resume_case(
                ledger, args.case_id, actor=args.actor, set_status=args.set_status,
                max_bytes=args.max_bytes,
            )
        if args.command == "review-add":
            return create_review_item(ledger, args.case_id, args.spec)
        if args.command == "review-inbox":
            return review_inbox(
                ledger, args.case_id, include_terminal=args.include_terminal,
                cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
            )
        if args.command == "review-decide":
            return decide_review_item(ledger, args.review_item_id, args.spec)
        if args.command == "case-outcome-add":
            return record_case_outcome(ledger, args.case_id, args.spec)
        if args.command == "case-outcomes":
            return case_outcomes(
                ledger, args.case_id, cursor=args.cursor, limit=args.limit,
                max_bytes=args.max_bytes,
            )
        if args.command == "impact-report":
            return impact_report(
                ledger, file_ids=args.file_ids, artifact_ids=args.artifact_ids,
                limit=args.limit,
            )
        if args.command == "impact-recompute":
            return recompute_impact(ledger, kind=args.kind, handle=args.handle)
        if args.command == "summary":
            if args.kind == "job":
                if not args.identifier:
                    raise ValueError("job summary requires a job ID")
                return job_summary(
                    ledger, args.identifier, cursor=args.cursor,
                    limit=args.limit, max_bytes=args.max_bytes,
                )
            if args.kind == "selection":
                if not args.identifier:
                    raise ValueError("selection summary requires a selection ID")
                return selection_summary(
                    ledger, args.identifier, cursor=args.cursor,
                    limit=args.limit, max_bytes=args.max_bytes,
                )
            if args.kind == "duplicates":
                return duplicate_summary(
                    ledger, root_id=resolve_root_id(ledger, args.root), cursor=args.cursor,
                    limit=args.limit, max_bytes=args.max_bytes,
                )
            if not args.identifier:
                raise ValueError("evidence summary requires a workflow name")
            return evidence_summary(
                ledger, args.identifier, workflow_version=args.version,
                root_id=resolve_root_id(ledger, args.root), selection_id=args.selection,
                cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
            )
        if args.command == "capabilities":
            return capabilities(ledger, intent=args.intent, max_bytes=args.max_bytes)
        if args.command == "context":
            return case_context(
                ledger, args.case_id, intent=args.intent, cursor=args.cursor,
                max_bytes=args.max_bytes,
            )
        if args.command == "explain":
            return explain(args.code)
        if args.command == "start":
            return start_task(
                ledger, args.path, objective=args.objective, case_id=args.case_id,
                max_bytes=args.max_bytes,
            )
        if args.command == "inspect":
            return inspect_task(ledger, args.case_id, max_bytes=args.max_bytes)
        if args.command == "find":
            return find_task(
                ledger, args.case_id, duplicates=args.duplicates,
                subtree=args.subtree, max_bytes=args.max_bytes,
            )
        if args.command == "enrich":
            return enrich_task(ledger, args.case_id)
        if args.command == "organize":
            return organize_task(
                ledger, args.case_id, effect=args.effect, destination=args.destination,
                structure=args.structure, subtree=args.subtree, preview=args.preview,
                max_bytes=args.max_bytes,
            )
        if args.command == "review":
            return review_task(ledger, args.case_id, max_bytes=args.max_bytes)
        if args.command == "apply":
            return apply_task(
                ledger, args.case_id, args.approved_plan, args.actor,
                trash_dir=args.trash_dir, expires_minutes=args.expires_minutes,
                max_bytes=args.max_bytes,
            )
        if args.command == "verify":
            return verify_task(
                ledger, args.case_id, deep=args.deep, max_bytes=args.max_bytes
            )
        if args.command == "undo":
            return undo_task(
                ledger, args.case_id, transaction_id=args.transaction_id,
                approve=args.approve, actor=args.actor, max_bytes=args.max_bytes,
            )
        if args.command == "resume":
            return resume_task(
                ledger, args.case_id, actor=args.actor, max_bytes=args.max_bytes
            )
        if args.command == "hash":
            return hash_files(
                ledger,
                root_id=resolve_root_id(ledger, args.root),
                limit=args.limit,
                page_size=args.page_size,
                hydration_policy=args.hydration_policy,
                audit_rehash_limit=args.audit_rehash_limit,
            )
        if args.command == "duplicates":
            return exact_duplicate_groups(
                ledger, root_id=resolve_root_id(ledger, args.root), limit=args.limit
            )
        if args.command == "extract-text":
            return enrich_text(
                ledger,
                selection_id=args.selection,
                root_id=resolve_root_id(ledger, args.root),
                limit=args.limit,
            )
        if args.command == "search":
            root_id = resolve_root_id(ledger, args.root)
            result = search_files(
                ledger, query=args.query, root_id=root_id, extensions=args.ext, limit=args.limit
            )
            if args.save_selection and result["items"]:
                result["selection"] = create_selection(
                    ledger,
                    file_ids=[item["file_id"] for item in result["items"]],
                    query={"type": "lexical", "query": args.query, "extensions": args.ext},
                    root_id=root_id,
                )
            return result
        if args.command == "semantic-search":
            root_id = resolve_root_id(ledger, args.root)
            result = semantic_search(
                ledger,
                query=args.query,
                model_name=args.model,
                device=args.device,
                root_id=root_id,
                limit=args.limit,
            )
            if args.save_selection and result["items"]:
                result["selection"] = create_selection(
                    ledger,
                    file_ids=[item["file_id"] for item in result["items"]],
                    query={"type": "semantic", "query": args.query, "model": args.model},
                    root_id=root_id,
                )
            return result
        if args.command == "vector-search":
            return vector_search(
                ledger, query=args.query, release_value=args.release, kind=args.kind,
                root_id=resolve_root_id(ledger, args.root), limit=args.limit,
                save_selection=args.save_selection,
            )
        if args.command == "selection-create":
            return create_selection(
                ledger,
                file_ids=args.file_ids,
                query={"type": "explicit", "reason": args.reason},
                root_id=resolve_root_id(ledger, args.root),
            )
        if args.command == "selection-show":
            return selection_details(ledger, args.selection_id)
        if args.command == "evidence-import":
            return import_artifacts(ledger, args.jsonl)
        if args.command == "evidence-list":
            return {"file_id": args.file_id, "artifacts": list_artifacts(ledger, args.file_id)}
        if args.command == "evidence-query":
            root_id = resolve_root_id(ledger, args.root)
            result = query_artifacts(
                ledger,
                kind=args.kind,
                root_id=root_id,
                decision=args.decision,
                provider=args.provider,
                minimum_confidence=args.minimum_confidence,
                limit=args.limit,
            )
            if args.save_selection and result["items"]:
                result["selection"] = create_selection(
                    ledger,
                    file_ids=[item["file_id"] for item in result["items"]],
                    query={
                        "type": "evidence",
                        "kind": args.kind,
                        "decision": args.decision,
                        "provider": args.provider,
                        "minimum_confidence": args.minimum_confidence,
                    },
                    root_id=root_id,
                )
            return result
        if args.command == "workflow-load":
            return register_workflow(ledger, args.spec)
        if args.command == "workflows":
            return list_workflows(ledger)
        if args.command == "evidence-coverage":
            if args.compact:
                return evidence_summary(
                    ledger, args.workflow, workflow_version=args.version,
                    selection_id=args.selection, root_id=resolve_root_id(ledger, args.root),
                    cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
                )
            return evidence_coverage(
                ledger,
                workflow=args.workflow,
                workflow_version=args.version,
                selection_id=args.selection,
                root_id=resolve_root_id(ledger, args.root),
            )
        if args.command == "correction-add":
            return add_correction(
                ledger,
                file_id=args.file_id,
                kind=args.kind,
                value=json.loads(args.value_json),
                reason=args.reason,
                actor=args.actor,
            )
        if args.command == "corrections":
            return list_corrections(ledger, args.file_id)
        if args.command == "taxonomy-load":
            return register_taxonomy(ledger, args.spec)
        if args.command == "taxonomies":
            return list_taxonomies(ledger)
        if args.command == "relationship-add":
            spec = json.loads(Path(args.spec).expanduser().read_text(encoding="utf-8"))
            return add_relationship(ledger, **spec)
        if args.command == "relationships":
            return list_relationships(ledger, args.file_id)
        if args.command == "relationships-build-exact":
            return build_exact_duplicate_relationships(ledger, resolve_root_id(ledger, args.root))
        if args.command == "relationships-build-near":
            return build_near_duplicate_relationships(
                ledger, resolve_root_id(ledger, args.root), phash_distance=args.phash_distance,
                dhash_distance=args.dhash_distance, max_files=args.max_files,
                max_pairwise_comparisons=args.max_pairwise_comparisons,
            )
        if args.command == "provenance-link":
            return link_artifact_input(
                ledger,
                artifact_id=args.artifact_id,
                role=args.role,
                input_artifact_id=args.input_artifact,
                input_file_id=args.input_file,
                input_hash=args.input_hash,
            )
        if args.command == "provenance-show":
            return artifact_provenance(ledger, args.artifact_id)
        if args.command == "provider-load":
            return register_provider(ledger, args.spec)
        if args.command == "providers":
            return list_providers(ledger)
        if args.command == "provider-enable":
            return set_provider_enabled(ledger, args.provider_id, enabled=not args.disable)
        if args.command == "policy-load":
            return register_policy(ledger, args.spec)
        if args.command == "policies":
            return list_policies(ledger)
        if args.command == "release-register":
            return register_model_release(ledger, args.spec)
        if args.command == "releases":
            return list_model_releases(ledger)
        if args.command == "eval-create":
            return create_eval_set(ledger, args.spec)
        if args.command == "eval-import-manifest":
            return import_retrieval_manifest(
                ledger, args.manifest, root=args.root
            )
        if args.command == "eval-sets":
            return list_eval_sets(ledger)
        if args.command == "eval-show":
            return eval_set_details(ledger, args.eval_set)
        if args.command == "eval-annotate":
            return add_eval_annotation(
                ledger, eval_item_id=args.eval_item_id, value=json.loads(args.value_json),
                kind=args.kind, actor=args.actor, reason=args.reason,
            )
        if args.command == "eval-run":
            return run_evaluation(
                ledger, args.eval_set, args.release, split=args.split,
                resource_profile=args.resource_profile, allow_cloud_text=args.allow_cloud_text,
            )
        if args.command == "eval-result-import":
            return import_eval_results(ledger, args.jsonl)
        if args.command == "eval-report":
            report = evaluation_report(ledger, args.eval_run_id)
            if args.markdown:
                destination = Path(args.markdown).expanduser().resolve()
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(report["markdown"], encoding="utf-8")
                report["markdown_path"] = str(destination)
            return report
        if args.command == "provider-benchmark":
            result = provider_benchmark(
                ledger, args.eval_set, args.release, split=args.split, repeat=args.repeat,
                resource_profile=args.resource_profile,
                allow_cloud_text=args.allow_cloud_text, max_total_cost_usd=args.max_total_cost_usd,
            )
            if args.markdown:
                destination = Path(args.markdown).expanduser().resolve()
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(result["markdown"], encoding="utf-8")
                result["markdown_path"] = str(destination)
            return result
        if args.command == "job-create":
            return create_evidence_job(
                ledger,
                workflow=args.workflow,
                policy=args.policy,
                workflow_version=args.version,
                selection_id=args.selection,
                root_id=resolve_root_id(ledger, args.root),
            )
        if args.command == "job-run":
            return run_job(
                ledger, args.job_id, worker_id=args.worker_id,
                limit=args.limit, lease_seconds=args.lease_seconds,
                resource_profile=args.resource_profile,
                allow_cloud_text=args.allow_cloud_text,
            )
        if args.command == "job-show":
            return job_details(ledger, args.job_id)
        if args.command == "job-cancel":
            return cancel_job(ledger, args.job_id)
        if args.command == "job-recover-leases":
            return {"recovered_count": recover_expired_leases(ledger, args.job)}
        if args.command == "job-result-import":
            return import_external_results(ledger, args.jsonl)
        if args.command == "query-run":
            result = run_query_spec(ledger, args.spec)
            if args.compact:
                return query_summary(
                    ledger, result, cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
                )
            return result
        if args.command == "query":
            root_id = resolve_root_id(ledger, args.root)
            spec = parse_query_dsl(args.expression, root=root_id, limit=args.limit)
            result = run_query_spec(ledger, spec)
            if args.format == "compact-table":
                return format_compact_table(ledger, result, max_bytes=args.max_bytes)
            return result
        if args.command == "cluster-run":
            return run_cluster(ledger, args.spec)
        if args.command == "cluster-compare":
            return cluster_compare(ledger, args.spec)
        if args.command == "cluster-summary":
            return cluster_summary(
                ledger, args.cluster_run_id, cursor=args.cursor, limit=args.limit,
                max_bytes=args.max_bytes,
            )
        if args.command == "cluster-show":
            return cluster_show(
                ledger, args.cluster_run_id, cluster_group_id=args.cluster_group_id,
                cursor=args.cursor, limit=args.limit, max_bytes=args.max_bytes,
            )
        if args.command == "cluster-interpretation-import":
            return import_cluster_interpretation(ledger, args.spec)
        if args.command == "cluster-revision-import":
            return import_cluster_revision(ledger, args.spec)
        if args.command == "cluster-selection":
            return cluster_selection(
                ledger, args.cluster_run_id, group_ids=args.group_ids, mode=args.mode,
                limit=args.limit,
            )
        if args.command == "organization-compile":
            return compile_organization_spec(ledger, args.spec, persist_proposal=not args.shadow)
        if args.command == "rule-save":
            return save_rule(ledger, args.spec)
        if args.command == "rules":
            return list_rules(ledger)
        if args.command == "rule-shadow":
            return shadow_rule(ledger, args.rule)
        if args.command == "review-export":
            return {
                "selection_id": args.selection_id,
                "kind": args.kind,
                "records": list(records_for_agent_review(ledger, args.selection_id, kind=args.kind, limit=args.limit)),
            }
        if args.command == "embed-text":
            return embed_text(
                ledger,
                model_name=args.model,
                device=args.device,
                selection_id=args.selection,
                root_id=resolve_root_id(ledger, args.root),
                limit=args.limit,
            )
        if args.command == "classify-sensitive":
            return run_sensitive_media_pipeline(
                ledger, selection_id=args.selection_id, config_path=args.config
            )
        if args.command == "proposal-create":
            spec = json.loads(Path(args.spec).expanduser().read_text(encoding="utf-8"))
            return create_proposal(ledger, spec)
        if args.command == "proposal-show":
            return proposal_details(ledger, args.proposal_id)
        if args.command == "proposal-preflight":
            return preflight(
                ledger,
                args.proposal_id,
                allow_unpaired=getattr(args, "allow_unpaired", False),
                quarantine_dir=settings.quarantine_dir,
                trash_dir=args.trash_dir,
            )
        if args.command == "approval-create":
            return create_approval(
                ledger, args.proposal_id, args.plan_hash, actor=args.actor,
                effects=args.effect, expires_minutes=args.expires_minutes,
                max_items=args.max_items, max_bytes=args.max_bytes,
            )
        if args.command == "approvals":
            rows = ledger.connection.execute(
                "SELECT * FROM capability_approvals ORDER BY created_at DESC LIMIT ?",
                (max(1, min(args.limit, 500)),),
            ).fetchall()
            return {"approvals": [dict(row) for row in rows]}
        if args.command == "proposal-apply":
            return apply_proposal(
                ledger, args.proposal_id, args.approval_id,
                actor=args.actor, quarantine_dir=settings.quarantine_dir,
                trash_dir=getattr(args, "trash_dir", None),
            )
        if args.command == "transaction-undo":
            return undo_transaction(ledger, args.transaction_id, args.approve, actor=args.actor)
        if args.command == "transaction-recovery":
            return transaction_recovery(ledger, args.transaction_id)
        if args.command == "locks":
            return {"locks": [dict(row) for row in ledger.connection.execute("SELECT * FROM root_locks ORDER BY acquired_at")]}
        if args.command == "quarantine":
            rows = ledger.connection.execute(
                "SELECT * FROM quarantine_entries ORDER BY created_at DESC LIMIT ?",
                (max(1, min(args.limit, 500)),),
            ).fetchall()
            return {"entries": [dict(row) for row in rows]}
        if args.command == "jobs":
            rows = ledger.connection.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (max(1, min(args.limit, 200)),)
            ).fetchall()
            return {"jobs": [dict(row) for row in rows]}
        if args.command == "transactions":
            rows = ledger.connection.execute(
                "SELECT * FROM transactions ORDER BY created_at DESC LIMIT ?", (max(1, min(args.limit, 200)),)
            ).fetchall()
            return {"transactions": [dict(row) for row in rows]}
    raise RuntimeError(f"unhandled command: {args.command}")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = dispatch(args)
        if getattr(args, "agent_output", False):
            # Agent-contract output is exact compact canonical JSON with one
            # trailing newline so the byte ceiling is deterministic.
            sys.stdout.write(canonical_json(result) + "\n")
        else:
            _emit(result)
    except PFIError as exc:
        print(
            canonical_json(error_envelope(exc, command=args.command)), file=sys.stderr
        )
        raise SystemExit(2) from exc
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(canonical_json({"ok": False, "error": str(exc), "command": args.command}), file=sys.stderr)
        raise SystemExit(2) from exc
