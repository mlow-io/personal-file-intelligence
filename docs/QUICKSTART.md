# Immediate Personal Quick Start

```sh
cd ~/personal-file-intelligence
bin/pfi bootstrap
bin/pfi scan "$HOME/Desktop" --hash
bin/pfi doctor
```

`bootstrap` loads the bundled document/sensitive-media workflows, initial taxonomy, native text provider, external-agent provider, and cheap-first default policy. It is idempotent.

## Simple search

```sh
bin/pfi extract-text --root "$HOME/Desktop"
bin/pfi search "invoice receipt" --root "$HOME/Desktop" --save-selection
```

## Requirement-driven enrichment

```sh
bin/pfi evidence-coverage basic-document-organization --selection SELECTION_ID
bin/pfi job-create basic-document-organization --selection SELECTION_ID --policy personal-default
bin/pfi job-run JOB_ID --worker-id codex
```

The job completes local text work and returns `external_requests` for unresolved classification. Write one JSONL result per request using `job_item_id`, `model`, `version`, `confidence`, and `payload`, then:

```sh
bin/pfi job-result-import /absolute/results.jsonl
bin/pfi evidence-coverage basic-document-organization --selection SELECTION_ID
```

## Precise search and organization

Copy the QuerySpec and OrganizationSpec examples, replace their handles, and compile:

```sh
bin/pfi query-run /absolute/my-query.json
bin/pfi organization-compile /absolute/my-organization.json --shadow
bin/pfi organization-compile /absolute/my-organization.json
bin/pfi proposal-show PROPOSAL_ID
bin/pfi proposal-preflight PROPOSAL_ID
```

After reviewing and explicitly approving the exact paths/effects/hash:

```sh
bin/pfi approval-create PROPOSAL_ID --plan-hash PLAN_HASH --effect move \
  --actor human --expires-minutes 15 --max-items ITEM_COUNT --max-bytes BYTE_COUNT
bin/pfi proposal-apply PROPOSAL_ID --approval APPROVAL_ID --actor human
```

Never script `approval-create` as an automatic consequence of proposal generation. The deliberate pause is the human authorization boundary.
