# Typed Query and Organization Contracts

The agentic boundary is intentionally narrow: an agent interprets the request, inspects evidence, and writes JSON. Deterministic code validates and compiles that JSON into immutable selections and exact plans.

## QuerySpec v1

Required `schema_version` is `1`. `root` may be a registered path or root ID. `include_mode` is `all` or `any`; `exclude` always excludes on any match. Supported predicates are:

- `extension_in` with `values`
- `mime_prefix` with `value`
- `path_glob` with `pattern`
- `lexical` with `query`
- `size_between` with optional `minimum` and `maximum`
- `modified_between` with optional nanosecond bounds
- `evidence` with `kind`, optional provider/confidence, `payload_equals`, or `payload_contains`
- `relationship` with `relation_type` and optional authority/review status

Current evidence means a completed artifact whose input hash still matches the file, or an active user correction. An identical spec and snapshot reuse the existing selection; changes produce `selection_refreshes` rather than silently rebasing an old handle.

## OrganizationSpec v1

The spec requires one single-root `selection_id` and ordered rules. Every rule has a `when` predicate list and an `action` of `move`, `copy`, or `quarantine`. Move and copy require a relative `destination_folder` and optional naming strategy (`preserve`, `prefix`, or `suffix`). Quarantine destinations are engine-controlled. `ambiguity_policy` is `first_match` or `error`; `unmatched_policy` is `leave` or `error`.

Compilation rejects traversal, absolute destinations, and duplicate destinations. It does not move anything. Without `--shadow`, it persists a draft proposal that still requires preflight and exact plan-bound approval.

See `examples/query-spec.example.json`, `examples/organization-spec.example.json`, and `examples/saved-rule.example.json`.
