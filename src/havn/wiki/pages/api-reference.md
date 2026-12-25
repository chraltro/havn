# API Reference

havn exposes a REST API via FastAPI at `http://localhost:3000`. All endpoints are prefixed with `/api/`. When authentication is enabled (`havn serve --auth`), include an `Authorization: Bearer <token>` header. Full OpenAPI docs are available at `/docs` when the server is running.

## Every route

This page does not list every endpoint. Feature pages describe the routes for their own area, for example [Notebooks](notebooks.md), [Versioning](versioning.md) and [Masking](masking.md). The running server lists all of them: open `http://localhost:3000/docs` for the interactive page, or fetch `http://localhost:3000/openapi.json` for the OpenAPI schema. The `/docs` page loads its scripts from a CDN, so it needs internet access; `/openapi.json` does not.

## Authentication

### POST /api/auth/login

Authenticate and receive a token.

```json
{"username": "admin", "password": "your-password"}
```

Returns: `{"token": "...", "username": "admin"}`

### GET /api/auth/me

Get the current authenticated user. Returns username, role, and display name.

### GET /api/auth/status

Check if auth is enabled and whether initial setup is needed.

Returns: `{"auth_enabled": true, "needs_setup": false}`

### POST /api/auth/setup

Create the first admin user. Only works when no users exist. Passwords set through the API must be at least 8 characters.

```json
{"username": "admin", "password": "a-long-passphrase", "role": "admin"}
```

## User Management

Requires `admin` role.

### GET /api/users

List all users (no passwords returned).

### POST /api/users

Create a new user.

```json
{"username": "analyst", "password": "analyst-passphrase", "role": "viewer", "display_name": "Data Analyst"}
```

### PUT /api/users/{username}

Update user role, password, or display name. Changing the password revokes all of the user's tokens (an admin changing their own password keeps the session that sent the request).

```json
{"role": "editor", "display_name": "Senior Analyst"}
```

### DELETE /api/users/{username}

Delete a user and revoke all their tokens.

## Secrets

Requires `admin` role.

### GET /api/secrets

List secrets (keys and masked values).

### POST /api/secrets

Set or update a secret.

```json
{"key": "DB_PASSWORD", "value": "new_value"}
```

### DELETE /api/secrets/{key}

Delete a secret from `.env`.

## Files

### GET /api/files

List project files as a tree structure.

### GET /api/files/{path}

Read a file's content. Returns `{path, content, language}`.

### PUT /api/files/{path}

Save or create a file. Allowed extensions: `.sql`, `.py`, `.yml`, `.yaml`, `.dpnb`, `.sqlfluff`.

```json
{"content": "SELECT 1"}
```

### POST /api/files/{path}/move

Move or rename a file.

```json
{"new_path": "transform/silver/renamed.sql"}
```

### DELETE /api/files/{path}

Delete a file. Optional `?drop_object=true` to also drop the corresponding database object.

## Query

### POST /api/query

Execute an ad-hoc SQL query with a role-based timeout (admin 300s, editor 120s, viewer 60s by default).

```json
{"sql": "SELECT * FROM gold.summary WHERE region = $region", "params": {"region": "US"}, "limit": 1000, "offset": 0}
```

`params` binds named `$name` placeholders as DuckDB prepared-statement values (no string interpolation, so values cannot inject SQL). Numbers and booleans are bound typed; strings can be cast in SQL (`$day::DATE`).

Returns: `{columns, column_types, rows, truncated, offset, limit}`

Also intercepts masking SQL commands: `SHOW MASKING POLICIES`, `CREATE MASKING POLICY ON ...`, `DROP MASKING POLICY <id>`.

### POST /api/query/explain

Get the DuckDB EXPLAIN plan (structured + raw text) for a query.

```json
{"sql": "SELECT * FROM gold.summary WHERE region = $region", "params": {"region": "US"}}
```

### POST /api/query/profile

Profile query performance with detailed execution metrics. Accepts the same `sql` and `params` fields.

```json
{"sql": "SELECT * FROM gold.summary WHERE region = 'US'"}
```

### POST /api/query/export-csv

Stream full query results as a CSV download (no row limit). Accepts the same `sql` and `params` fields.

## Tables

### GET /api/tables

List warehouse tables and views. Optional `?schema=gold` filter.

Returns: `[{schema, name, type}]`

### GET /api/tables/{schema}/{table}

Describe a table's columns.

Returns: `{schema, name, columns: [{name, type, nullable}]}`

### GET /api/tables/{schema}/{table}/sample

Get sample rows with pagination.

Query params: `?limit=100&offset=0`

Returns: `{schema, table, columns, rows, limit, offset}`

### GET /api/tables/{schema}/{table}/profile

Get column-level statistics: null counts, distinct counts, min/max, averages, sample values.

### GET /api/autocomplete

Get table and column names for query editor autocomplete.

## Models

### GET /api/models

List all SQL transform models with metadata.

Returns: `[{name, schema, full_name, materialized, depends_on, path, content_hash}]`

### POST /api/models/create

Create a new SQL model file.

```json
{"name": "my_model", "schema_name": "silver", "materialized": "table", "sql": "SELECT 1"}
```

### GET /api/models/{model_name}/notebook-view

Get a notebook-style view combining SQL source, sample data, lineage, and dependencies.

### POST /api/transform

Run the SQL transformation pipeline.

```json
{"targets": null, "force": false}
```

### POST /api/check

Validate models, run assertions, and run contracts.

### POST /api/diff

Compare SQL output against materialized tables.

```json
{"targets": null, "target_schema": null, "full": false}
```

## DAG

### GET /api/dag

Get the model dependency DAG (nodes and edges).

### GET /api/dag/full

Get the full DAG including seeds, sources, ingest scripts, and exposures.

## Lineage

### GET /api/lineage/{model_name}

Get column-level lineage for a model. Returns `{model, columns, depends_on}`.

### GET /api/lineage

Get column-level lineage for all models.

### GET /api/impact/{model_name}

Analyze downstream impact. Optional `?column=name` for column-level analysis.

## Pipeline

### POST /api/run

Run an ingest or export script.

```json
{"script_path": "ingest/customers.py"}
```

### POST /api/stream/{stream_name}/start

Start a pipeline stream in the background. Returns immediately.

```json
{"force": false}
```

Returns: `{status, stream, run_id, timestamp}`

### GET /api/stream/events

Server-Sent Events (SSE) for real-time pipeline execution progress. Reads from event buffer instead of executing.

Query params: `?from_event=0` (resume from event number)

Each event includes step type, target, status, row count, duration, and error messages.

### GET /api/stream/active

Get current pipeline running state, total events emitted, and completion status.

Returns: `{running, total_events, finished, current_task?, error?}`

### GET /api/stream/{stream_name}/events

(Legacy) Server-Sent Events endpoint. Starts pipeline immediately and streams progress. Use `/api/stream/{stream_name}/start` + `/api/stream/events` for decoupled flow.

### POST /api/stream/cancel

Cancel a running stream.

### GET /api/streams

List configured streams with steps and schedules.

### GET /api/history

Get run history. Optional `?limit=50`.

### GET /api/scheduler

Get scheduler status and scheduled streams.

## Connectors

### GET /api/connectors/available

List all available connector types with their parameters and descriptions.

### GET /api/connectors

List connectors configured in the project.

### POST /api/connectors/test

Test a connector without setup.

```json
{"connector_type": "postgres", "config": {"host": "...", "database": "..."}}
```

### POST /api/connectors/discover

Discover available resources for a connector.

```json
{"connector_type": "postgres", "config": {"host": "..."}}
```

### POST /api/connectors/setup

Full connector setup: test, generate script, update config.

```json
{
  "connector_type": "postgres",
  "connection_name": "prod_db",
  "config": {"host": "...", "database": "..."},
  "tables": ["users", "orders"],
  "target_schema": "landing",
  "schedule": "0 6 * * *"
}
```

### POST /api/connectors/regenerate/{connection_name}

Regenerate the ingest script for an existing connector.

### POST /api/connectors/sync/{connection_name}

Run sync for a configured connector.

### DELETE /api/connectors/{connection_name}

Remove a connector (script and config).

### GET /api/connectors/health

Get last sync status for each connector.

### POST /api/webhook/{webhook_name}

Receive inbound webhook data. Stores in `landing.<name>_inbox`.

## Data Import

### POST /api/import/preview-file

Preview an uploaded CSV/Parquet file before importing.

### POST /api/import/file

Import an uploaded file into a landing table.

### POST /api/import/test-connection

Test an external database connection for import.

### POST /api/import/from-connection

Import data from an external database.

```json
{
  "connection_type": "postgres",
  "config": {"host": "...", "database": "..."},
  "source_table": "users",
  "target_schema": "landing",
  "target_table": "users"
}
```

### POST /api/upload

Upload a file to the project.

## CDC

### GET /api/cdc

Get CDC state for all tracked connectors.

### GET /api/cdc/{connector_name}

Get CDC state for a specific connector.

### POST /api/cdc/{connector_name}/reset

Reset CDC watermarks for a connector.

## Data Quality

### GET /api/freshness

Check model freshness. Optional `?max_hours=24`.

### GET /api/profiles

Get profile stats for all models.

### GET /api/profiles/{model_name}

Get profile stats for a specific model.

### GET /api/assertions

Get recent assertion results. Optional `?limit=100`.

### GET /api/assertions/{model_name}

Get assertion results for a specific model.

### GET /api/alerts

Get alert history. Optional `?limit=50`.

### POST /api/alerts/test

Send a test alert.

```json
{"channel": "slack", "slack_webhook_url": "https://hooks.slack.com/..."}
```

### GET /api/contracts

List all discovered contracts.

### POST /api/contracts/run

Run all data contracts.

### GET /api/contracts/history

Get contract evaluation history.

## Masking

### GET /api/masking/methods

List all available masking methods with descriptions, categories, example input/output, and config schemas. No authentication required.

Returns:

```json
[
  {
    "id": "hash",
    "name": "SHA-256 Hash",
    "description": "One-way hash, first 8 hex chars. Irreversible.",
    "category": "general",
    "example": {"input": "john@example.com", "output": "a1b2c3d4"},
    "config": []
  }
]
```

Categories: `general`, `pii`, `financial`, `analytics`.

### GET /api/masking/policies

List all masking policies.

### POST /api/masking/policies

Create a new masking policy. The `method` field must be one of: `hash`, `redact`, `null`, `partial`, `email`, `phone`, `credit_card`, `first_initial`, `ip_address`, `range`, `noise`, `date_shift`, `truncate`, `consistent_hash`.

```json
{
  "schema_name": "gold",
  "table_name": "customers",
  "column_name": "email",
  "method": "hash",
  "method_config": {},
  "condition_column": null,
  "condition_value": null,
  "exempted_roles": ["admin"]
}
```

### GET /api/masking/policies/{policy_id}

Get a specific masking policy.

### PUT /api/masking/policies/{policy_id}

Update a masking policy.

### DELETE /api/masking/policies/{policy_id}

Delete a masking policy.

## Schema Sentinel

### POST /api/sentinel/check

Run a schema check on all configured sources. Returns diffs with impact analysis.

### GET /api/sentinel/diffs

Get recent schema diffs. Optional `?limit=50`.

### GET /api/sentinel/impacts/{diff_id}

Get impact analysis for a specific diff.

### GET /api/sentinel/sources

Get all monitored sources with existence status.

### GET /api/sentinel/history/{source_name}

Get schema snapshot history for a source. Optional `?limit=20`.

### POST /api/sentinel/resolve

Mark an impact as resolved/dismissed.

```json
{"diff_id": "diff_123", "model_name": "silver.customers"}
```

### POST /api/sentinel/apply-fix

Apply a rename fix to a model SQL file.

```json
{"model_path": "transform/silver/customers.sql", "old_name": "customer_name", "new_name": "full_name"}
```

## Pipeline Rewind

### GET /api/rewind/runs

List pipeline runs with timestamps, status, trigger type, and model count.

### GET /api/rewind/snapshots

List all snapshot metadata.

### GET /api/rewind/snapshots/{run_id}

Get snapshots for a specific run.

### GET /api/rewind/sample/{run_id}/{model_name}

Preview snapshot data. Optional `?limit=50`.

### POST /api/rewind/restore

Restore a model from a snapshot.

```json
{"run_id": "run-123", "model_name": "gold.customers", "cascade": true}
```

### GET /api/rewind/downstream/{model_name}

Get downstream models for cascade rebuild.

### POST /api/rewind/gc

Run garbage collection on expired snapshots.

## Versioning

### GET /api/versions

List all warehouse versions.

### POST /api/versions

Create a new version snapshot.

```json
{"description": "before-refactor"}
```

### GET /api/versions/{version_id}

Get version details including table list and metadata.

### GET /api/versions/{from_version}/diff

Diff two versions. Optional `?to_version=...` (defaults to current state).

### POST /api/versions/{version_id}/restore

Restore tables from a version.

### GET /api/versions/timeline/{table_name}

Get version history for a specific table.

## Snapshots

Named project snapshots are CLI only: `havn snapshot create|list|delete`. There is no snapshot endpoint.

## Backup

### POST /api/backup

Create a verified backup with SHA-256 checksum. Optional body:

```json
{"no_verify": false, "note": "before deploy", "keep": 10}
```

Returns: `{path, size_bytes, sha256, timestamp}`

### GET /api/backups

List all tracked backups from the manifest.

### POST /api/backup/verify

Verify a backup file's integrity against its stored checksum.

```json
{"path": "_backups/warehouse_20260407_120000.duckdb"}
```

### POST /api/backup/restore

Restore the warehouse from a backup.

```json
{"path": "_backups/warehouse_20260407_120000.duckdb"}
```

### POST /api/backup/cleanup

Remove old backups, keeping the most recent N.

```json
{"keep": 5}
```

## Catalog

### GET /api/seeds

List all seed CSV files.

### POST /api/seeds

Load all seeds.

```json
{"force": false, "schema_name": "seeds"}
```

### GET /api/sources

List declared sources from project.yml.

### GET /api/sources/freshness

Check source freshness against SLAs.

### GET /api/exposures

List declared exposures.

### GET /api/environment

Get current and available environments.

### PUT /api/environment/{env_name}

Switch the active environment.

### GET /api/overview

Get platform overview: schemas, tables, rows, recent runs, connectors.

## Documentation

### GET /api/docs/markdown

Generate markdown documentation for the project.

### GET /api/docs/structured

Generate structured documentation for the UI.

## Lint

### POST /api/lint

Lint SQL files.

```json
{"fix": false}
```

### POST /api/lint/file

Lint a single file.

```json
{"path": "transform/silver/customers.sql", "fix": false}
```

### GET /api/lint/config

Get current lint configuration.

### PUT /api/lint/config

Update lint configuration.

### DELETE /api/lint/config

Reset lint configuration to defaults.

## Git Operations

### GET /api/git/status

Get git status: branch, dirty flag, changed files, last commit.

Returns: `{is_git_repo, branch, dirty, changed_files, files, last_commit, last_message}`

If the project is not a git repository, returns `{is_git_repo: false}`.

### GET /api/git/log

Get commit history.

Query params: `?limit=20`

Returns: `[{hash, message, author, date}]`

### GET /api/git/diff

Get diff text for working directory or staged changes.

Query params: `?file=path/to/file&staged=false`

Returns: `{diff: "..."}`

### GET /api/git/branches

List all branches.

Returns: `[{name, current}]`

### GET /api/git/stash

List stashed changes.

Returns: `[{index, message}]`

### GET /api/git/remote

Get the remote URL.

Returns: `{url: "..." | null}`

### POST /api/git/stage

Stage files for commit. Requires `write` permission.

```json
{"files": ["transform/silver/customers.sql", "ingest/load.py"]}
```

Returns: `{status: "staged", files: [...]}`

### POST /api/git/unstage

Unstage files. Requires `write` permission.

```json
{"files": ["transform/silver/customers.sql"]}
```

Returns: `{status: "unstaged", files: [...]}`

### POST /api/git/commit

Create a commit from staged changes. Requires `write` permission.

```json
{"message": "Add customer transform"}
```

Returns the commit result, or 500 if no staged changes.

### POST /api/git/pull

Pull from a remote. Requires `write` permission.

```json
{"remote": "origin", "branch": null}
```

### POST /api/git/push

Push to a remote. Requires `write` permission.

```json
{"remote": "origin", "branch": null}
```

### POST /api/git/branch

Create a new branch. Requires `write` permission.

```json
{"name": "feature/new-model", "checkout": true}
```

Returns: `{status: "created", name: "...", checked_out: true}`

### POST /api/git/checkout

Switch to a branch. Requires `write` permission.

```json
{"branch": "main"}
```

Returns: `{status: "checked_out", branch: "main"}`

### DELETE /api/git/branch

Delete a branch. Requires `write` permission.

Query params: `?name=feature/old-branch`

Returns: `{status: "deleted", name: "..."}`

### POST /api/git/stash

Stash working directory changes. Requires `write` permission.

```json
{"message": "WIP: customer model"}
```

### POST /api/git/stash/pop

Pop the latest stash entry. Requires `write` permission.

### POST /api/git/discard

Discard working directory changes for specific files. Requires `write` permission.

```json
{"files": ["transform/silver/customers.sql"]}
```

Returns: `{status: "discarded", files: [...]}`

## Governance

Admin-only endpoints need the `manage_users` permission (the admin role). Changes are audit logged. See [Governance](governance.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/governance` | read | Governance report: policies, classifications, PII reaching gold |
| GET | `/api/governance/row-policies` | admin | List row-level security policies |
| POST | `/api/governance/row-policies` | admin | Create a row policy |
| PUT | `/api/governance/row-policies/{policy_id}` | admin | Update a row policy |
| DELETE | `/api/governance/row-policies/{policy_id}` | admin | Delete a row policy |
| PUT | `/api/users/{username}/attributes` | admin | Set a user's attributes, read in policies through `havn_attr('key')` |
| POST | `/api/governance/preview` | admin | Run a query as another user or role to see what they see |

## Branches

Requires `branches.enabled` in `project.yml`. See [Branches](branches.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/branch` | read | Active branch and whether branch warehouses are enabled |
| GET | `/api/branch/status` | read | Branch, warehouse, locally built versus deferred models |
| POST | `/api/branch/build` | execute | Build the models the branch changed |
| POST | `/api/branch/diff` | read | Data diff of the branch's models against the base |
| GET | `/api/branch/list` | read | Branch warehouses on disk |

## Sharing and Published Dashboards

Published pages are served at `/p/<key>` (a signed-in link id or a public link token) and are the only pages that may be framed, by origins in `sharing.embed.allowed_origins`. See [Dashboards and sharing](dashboards-sharing.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/p/{key}` | link | Published dashboard page (served by the web UI; data comes from `/api/published/...`) |
| GET | `/api/dashboards/{dashboard_id}/shares` | write | Links for a dashboard |
| POST | `/api/dashboards/{dashboard_id}/shares` | write (public links: admin) | Create a signed-in or public link |
| GET | `/api/shares` | write | All links |
| PATCH | `/api/shares/{share_id}` | write (public links: admin) | Change expiry or the identity a public link runs as |
| DELETE | `/api/shares/{share_id}` | write (public links: admin) | Revoke a link |
| GET | `/api/published/{key}` | none for public links, read for signed-in | The dashboard definition and data freshness |
| POST | `/api/published/{key}/query` | same | Run one of the dashboard's saved queries |
| POST | `/api/published/{key}/filters/{filter_id}/options` | same | Options for a dashboard filter |

## Reports

Scheduled dashboard reports. Changes, sends and previews need the report's owner or an admin.

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/reports/capabilities` | write | Whether charts, PDF and PNG are available |
| GET | `/api/reports` | write | List reports |
| POST | `/api/reports` | write | Create a report |
| GET | `/api/reports/{report_id}` | write | Get a report |
| PUT | `/api/reports/{report_id}` | write | Update a report |
| DELETE | `/api/reports/{report_id}` | write | Delete a report |
| POST | `/api/reports/{report_id}/send` | write | Send now; `?force=true` ignores the condition |
| POST | `/api/reports/{report_id}/preview` | write | Render without sending |
| GET | `/api/reports/{report_id}/render` | write | Rendered report; `?format=pdf`, `png` or `html` |

## Ask

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/ask/status` | read | Whether a provider is configured |
| POST | `/api/ask` | read | Answer a question from the metrics catalog |
| POST | `/api/ask/accept-metric` | write | Save a suggested metric definition to `metrics/` |
| POST | `/api/ask/eval` | read | Run question to spec evals and report accuracy |

## Change Sets

Verified agent edits. See [Ask and change sets](ask.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/changesets` | write | List change sets (`?open=true` for unapplied) |
| GET | `/api/changesets/{cs_id}` | write | Files and verification report |
| POST | `/api/changesets` | write | Submit a change set; it is verified on submission |
| POST | `/api/changesets/{cs_id}/verify` | write | Re-run verification |
| POST | `/api/changesets/{cs_id}/apply` | write | Write a verified change set into the project |
| POST | `/api/changesets/{cs_id}/discard` | write | Discard without applying |

## Performance

Endpoints that return plans or build errors need `write`, because those carry literal values. See [Performance](performance.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/perf/summary` | read | Totals over `?days=` |
| GET | `/api/perf/slowest` | read | Slowest models |
| GET | `/api/perf/trend` | read | Duration trend for `?models=` |
| GET | `/api/perf/regressions` | read | Builds much slower than their own history |
| GET | `/api/perf/advice` | read | Advice with evidence |
| POST | `/api/perf/advice/state` | write | Dismiss, snooze or reopen an advice rule |
| GET | `/api/perf/models/{model}` | write | Build history and captured plans for a model |
| GET | `/api/perf/builds/{build_id}` | write | One build with its plan |
| GET | `/api/perf/diff` | write | Plan diff between a fast and a slow build (`?fast=&slow=`) |
| GET | `/api/perf/runs` | write | Recent pipeline runs |
| GET | `/api/perf/runs/{run_id}/critical-path` | read | Critical path of a run |

## Live Models

See [Live models](live-models.md).

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/api/live/status` | read | Live models: status, lag, events per second |
| GET | `/api/live/events` | read | Event stream of refreshes (`?after=`) |
| POST | `/api/live/start` | execute | Start the live runner in the server |
| POST | `/api/live/stop` | execute | Stop it |
| POST | `/api/live/models/{model}/pause` | execute | Pause a live model |
| POST | `/api/live/models/{model}/resume` | execute | Resume a live model |
| POST | `/api/live/models/{model}/refresh` | execute | Refresh a live model now |
| POST | `/api/live/sources/{source}/advance` | execute | Announce rows committed to a landing table |

## Metrics and Health

| Method | Path | Permission | Description |
|---|---|---|---|
| GET | `/metrics` | `telemetry.prometheus` token, or read when auth is on | Prometheus scrape endpoint; 404 while `telemetry.prometheus.enabled` is false. See [Telemetry](telemetry.md) |
| GET | `/health` | none | Liveness alias |
| GET | `/api/health` | none | Health check for a monitor |
| GET | `/api/health/details` | read | The same with names and times |
| GET | `/api/metrics` | see route | Platform metrics summary |
| GET | `/api/metrics/models` | see route | Per-model metrics |

## Notebooks

### POST /api/notebooks/save/{name}

Save a notebook.

```json
{"cells": [...]}
```

### POST /api/notebooks/create/{name}

Create a new notebook.

### POST /api/notebooks/run/{name}

Run an entire notebook (all cells sequentially).

### POST /api/notebooks/run-cell/{name}

Run a single cell.

```json
{"cell_index": 2}
```

### POST /api/notebooks/promote-to-model

Convert a notebook SQL cell to a transform model.

```json
{"notebook_name": "explore.dpnb", "model_name": "my_model", "schema_name": "silver"}
```

### POST /api/notebooks/model-to-notebook/{model_name}

Convert a model to a notebook for interactive exploration.

### POST /api/notebooks/debug/{model_name}

Generate a debug notebook for a failed model.

## Monitoring and Metrics

### GET /api/health

Returns whether the server answers, and what a monitor should watch. Counts and booleans only, because it needs no login:

```json
{
  "status": "ok", "database": true, "boot": 1798200000.0,
  "healthy": true, "disk_low": false, "scheduler_running": true,
  "schedules": 4, "schedules_failing": 0
}
```

| Field | Meaning |
|---|---|
| `status` | `ok` whenever the server answers, also when nothing else is |
| `database` | The warehouse can be read |
| `healthy` | `false` when the warehouse cannot be read, a schedule is failing, schedules exist but no scheduler runs, or the disk is low. Watch this one |
| `disk_low` | Less than 1 GB free, or less than the size of the warehouse file (a backup needs that much) |
| `scheduler_running` | A scheduler has reported within the last three minutes |
| `schedules` | Scheduled streams, jobs and reports; `null` when the warehouse cannot be read |
| `schedules_failing` | How many of them last failed, were cut off or were missed. A later run that succeeds, also one started by hand, clears it |

### GET /api/health/details

Needs `read`. The same picture with names: `schedules` lists each stream, job and report (reports only for users who can write) with `last_status`, `last_success_at`, `last_failure_at` and `failing`; `last_failure` is the newest one still failing; `disk` has `free_bytes` and `total_bytes`; `scheduler` has `last_seen`.

### GET /api/metrics

System metrics including memory usage, database size, and connection stats.

### GET /api/metrics/models

Model-specific metrics: build times, row counts, change frequency.

### GET /api/metrics/slow-queries

Slow query log sorted by execution time.

### GET /api/audit

Audit log of user actions. Optional `?limit=100`.

## Circuit Breakers

### GET /api/circuits

List circuit breaker states.

### POST /api/circuits/{name}/reset

Reset a tripped circuit breaker.

## Collaboration

### GET /api/sessions

List active collaboration sessions.

### POST /api/sessions

Create a new collaboration session.

### GET /api/sessions/{session_id}

Get session details.

### DELETE /api/sessions/{session_id}

Delete a collaboration session.

### POST /api/sessions/{session_id}/query

Run a shared query within a session.

### WebSocket /ws/collaboration/{session_id}

Real-time collaboration WebSocket for concurrent editing with live cursor and selection sync.

## Configuration

### GET /api/config/database

Get current database configuration (threads, memory_limit).

### PUT /api/config/database

Update database configuration.

```json
{"threads": 8, "memory_limit": "4GB"}
```

## Wiki

### GET /api/wiki

List all wiki pages with slugs, titles, and categories.

### GET /api/wiki/search/{query}

Search wiki pages by keyword. Returns matching pages with excerpts.

### GET /api/wiki/{slug}

Get a wiki page by slug. Returns title, content (markdown), and category.

## Agent

### GET /api/agents

List available AI agent adapters.

### WebSocket /ws/agent

AI agent streaming WebSocket for the sidebar assistant. Supports code generation, debugging, and optimization commands.
