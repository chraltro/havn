# API Reference

havn exposes a REST API via FastAPI at `http://localhost:3000`. All endpoints are prefixed with `/api/`. When authentication is enabled (`havn serve --auth`), include an `Authorization: Bearer <token>` header.

## Every route

This page does not list every endpoint. Feature pages describe the routes for their own area, for example [Notebooks](notebooks), [Versioning](versioning) and [Masking](masking). The running server lists all of them: open `http://localhost:3000/docs` for the interactive page, or fetch `http://localhost:3000/openapi.json` for the OpenAPI schema. The `/docs` page loads its scripts from a CDN, so it needs internet access; `/openapi.json` does not.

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

While setup is needed on a server started with `HAVN_SETUP_CODE`, the answer also has `"setup_code_required": true`. With `HAVN_SETUP=off`, `needs_setup` is always `false`.

### POST /api/auth/setup

Create the first admin user. Only works when no users exist. Passwords set through the API must be at least 8 characters.

```json
{"username": "admin", "password": "a-long-passphrase", "role": "admin"}
```

With `HAVN_SETUP_CODE` set on the server, add `"setup_code"`; without the right code the answer is 403. With `HAVN_SETUP=off` it is always 403. See [Servers others can reach](auth.md#servers-others-can-reach).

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

### PUT /api/files

Save several files as one unit: all of them land, or none do. Every file is
hash-checked before any is written, and anything already written is restored
if a later write fails. Returns `409` with `{conflict, stale, current_hashes}`
when a file no longer matches its `expected_hash`.

```json
{"files": [{"path": "transform/silver/customers.sql", "content": "SELECT 1", "expected_hash": "a1b2c3"}]}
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

Return the DuckDB EXPLAIN plan (structured + raw text). Accepts the same `sql` and `params` fields.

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

List SQL transform models with metadata.

Query parameters:

| Name | Description |
|---|---|
| `select` | Graph selector filtering the list, e.g. `tag:daily`, `+gold.orders`, `gold.fct_*`. Omit to list everything. `state:` is not available here: this endpoint is read-only and has no warehouse connection to compare hashes against. |

Returns: `[{name, schema, full_name, materialized, depends_on, path, content_hash, tags}]`

### POST /api/transform

Run the SQL transformation pipeline.

```json
{"targets": null, "exclude": null, "force": false}
```

`targets` and `exclude` are graph selectors, the same grammar as
`havn transform` (see [Selecting models](transforms#selecting-models)). A plain
`"gold.orders"` is an exact match, so a caller that sends one model name keeps
working.

```json
{"targets": ["state:modified+"], "exclude": ["tag:expensive"]}
```

A selector that matches nothing is a 400 naming it, not an empty success: a
typo would otherwise be indistinguishable from "everything was already up to
date". When some selectors matched and others did not, the run goes ahead and
the response carries the rest:

```json
{"results": {"gold.orders": "built"}, "warnings": ["Unknown selector method 'taggg'."]}
```

### POST /api/models/create

Create a new SQL model file.

```json
{"name": "my_model", "schema_name": "silver", "materialized": "table", "sql": "SELECT 1"}
```

### POST /api/check

Validate models, run assertions, and run contracts.

### POST /api/diff

Compare SQL output against materialized tables.

```json
{"targets": null, "target_schema": null, "full": false}
```

### GET /api/models/{model_name}/notebook-view

Get a notebook-style view combining SQL source, sample data, lineage, and dependencies.

### GET /api/models/workbench?path=transform/silver/orders.sql

Everything the editor workbench shows for the model defined in `path` (a
project-relative file path; 404 if no model is defined there): `model`,
`materialized`, `description`, `upstream` / `downstream` (direct, each with
its file `path`), `downstream_all` (transitive, nearest first), `columns`
(name, type from the last build, `@col` description), `checks` (every
`@assert` and `@grain` with its latest `passed` / `detail` / `checked_at`, plus
`failing_sql`, a query returning the violating rows, or `null` for
`row_count` checks), the last 10 transform `runs`, and `state` (`built`,
`last_run_at`, `row_count`, `changed_since_build`).

## Home

### GET /api/home

The Home page in one call:

- `project_name`, `is_sample`, `has_data`.
- `tiles.models`: `total`, `changed`, `never_built`, `up_to_date`.
- `tiles.checks`: `passed`, `failed`, `warned`, `contracts_failed`, from the
  latest result of each check still declared in its model.
- `tiles.last_run`: the latest pipeline run.
- `tiles.warehouse`: `size_bytes` and `last_backup`.
- `attention`: up to 25 items `{kind, severity, title, subject, detail, at,
  path, sql}`, errors first. `kind` is `build`, `assertion`, `contract`,
  `freshness` or `anomaly`. `sql` returns a failed check's violating rows.
- `attention_total`: the count before the 25-item cap.
- `runs`: pipeline runs from the last 24 hours, oldest first.
- `layers`: `[{schema, models: [{name, full_name, path, status, ...}]}]`.
  `status` is `failing`, `blocked`, `changed`, `never_built`, `fresh` or
  `source`.

## Deploy

### GET /api/deploy/targets

`{environments: [{name, active, production, database, exists}], default_ref}`.
With no `environments:` in project.yml, the one warehouse is `default`.

### GET /api/deploy/plan?env=prod&ref=main

The models deploying `ref` to `env` would rebuild, in build order: `{env, ref,
commit, models}`. Changes nothing.

### POST /api/deploys

Body `{env, ref, pr_id?}`, execute permission. Starts the deploy in the
background and returns its record with `status: "running"`.

### GET /api/deploys?pr_id=&limit= and GET /api/deploys/{id}

Deploy records: `{id, env, ref, commit, pr_id, deployed_by, status, started_at,
finished_at, duration_ms, models, results, failed, version_id, restored,
error, restorable}`. `status` is `running`, `success`, `up_to_date`,
`rolled_back` or `error`. `failed` maps each model that did not build to
`{status, error}`. `restorable` is true for a deploy a server restart cut
short whose pre-deploy snapshot survived.

### POST /api/deploys/{id}/restore

Execute permission. Puts an interrupted deploy's target back as it was before
the deploy, from its snapshot, and returns the record with `status:
"rolled_back"`. 409 when the deploy has nothing to restore or another deploy
is running. Home lists restorable deploys under "Needs attention".

## DAG

### GET /api/dag

Get the model dependency DAG (nodes and edges).

### GET /api/dag/full

Get the full DAG including seeds, sources, ingest scripts, and exposures.

Each model node carries `package`: `null` for the project's own models, the
package name for models that came from `havn_packages/`.

## Packages

### GET /api/packages

Installed packages with their source, rev, resolved commit, manifest version
and model/macro counts, plus `declared` (the `packages:` block) and `missing`
(declared but not installed).

### POST /api/packages/install

Install every declared package and rewrite `havn_packages.lock`. Body:
`{"upgrade": false}`. Requires execute permission. Returns one result per
package (`status` is `installed`, `unchanged` or `error`) plus the refreshed
listing.

## Lineage

### GET /api/lineage/{model_name}

Get column-level lineage for a model. Returns `{model, columns, depends_on}`.

### GET /api/lineage

Get column-level lineage for all models.

### GET /api/impact/{model_name}

Analyze downstream impact. Optional `?column=name` for column-level analysis.

## Rename

See [Refactoring](refactoring.md) for what the blockers mean.

### GET /api/rename/references

`?model=silver.customers&column=customer_id`. Every place the column is
written, with a character range per site, plus the places the index could not
see through. Read permission.

Returns `{model, column, sites, blocked, models}`.

### POST /api/rename/plan

The splices a rename would make and the file contents they produce. Writes
nothing. Read permission. A refusal comes back as `{error}` with an empty
`edits`, not as an HTTP error.

```json
{"model": "silver.customers", "column": "customer_id", "new_name": "cust_id", "force": false}
```

Returns `{model, column, new_name, sites, blocked, edits, files}`. Each entry
in `files` carries the new `content` and the `file_hash` of what is on disk
now, to hand back to `/apply`.

### POST /api/rename/apply

Apply the rename to every file it touches, or to none of them. Write
permission. `409` when a file changed since the plan was made, `400` when the
rename is refused.

```json
{"model": "silver.customers", "column": "customer_id", "new_name": "cust_id",
 "hashes": {"transform/silver/customers.sql": "a1b2c3"}}
```

## Pipeline

### POST /api/run

Run an ingest or export script.

```json
{"script_path": "ingest/customers.py"}
```

### POST /api/stream/{stream_name}/start

Start a pipeline in a background thread. Returns immediately with
`{"status": "started", "stream_name": "..."}` or `{"status": "already_running"}`.
This is the preferred entry point; the legacy single-shot
`POST /api/stream/{name}` still works for short pipelines.

Optional query parameter: `?force=true`.

### GET /api/stream/events

Server-sent events for the currently running pipeline. Emits:
`start`, `step_start`, `model_start`, `model_end`, `complete`, `error`.
Events are pushed via a server-side `threading.Condition`, so listeners do
not poll. Heartbeat (`: keepalive`) every 15 seconds when idle.

### GET /api/stream/active

Snapshot of the current pipeline state: `{ running, operation,
operation_label, stream_name, started_at, total_events, finished, status,
duration_seconds }`. Stale runs older than 10 minutes are auto-cleared.

### POST /api/stream/cancel

Request cancellation of the running pipeline. No new script or model
starts. A running ingest or export script is stopped (DuckDB is interrupted
and the script thread is stopped, as a timeout does) and reported with
status `skipped` and the error "Cancelled while running"; a model being
built finishes. The run's `complete` event (status `cancelled`) comes only
once nothing is running, and only then can another run start. A script that
cannot be interrupted (blocked in a long call) keeps the run cancelling until
it returns; so does a script run in a governed child process.

### GET /api/stream/{name}/events

Legacy: starts stream `name` and streams its events. Answers 409 when
another operation (or a scheduled run) is in progress, instead of streaming
that operation's events.

### GET /api/streams

List configured streams with steps and schedules.

### GET /api/history

Get run history. Optional `?limit=50`.

### GET /api/scheduler

Get scheduler status and scheduled streams.

## Connectors

### GET /api/connectors/available

List all available connector types with parameters.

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

Receive webhook data and store in `landing.<name>_inbox`.

Authentication: requires a shared secret. Set
`HAVN_WEBHOOK_SECRET_<NAME>` (per-webhook) or `HAVN_WEBHOOK_SECRET` (global)
and pass it as the `X-Havn-Webhook-Secret` header. To run open for local
development set `HAVN_WEBHOOK_OPEN=true`. Payloads are capped at 5 MB.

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

### GET /api/unit-tests

List the model unit tests declared in `tests/unit/*.yml`, plus any load errors.

### POST /api/unit-tests/run

Run the unit tests, optionally filtered to one model. Requires `execute`
permission; the tests themselves run in memory and never touch the warehouse.

```json
{"model": "silver.customers"}
```

## Masking

### GET /api/masking/policies

List all masking policies.

### POST /api/masking/policies

Create a new masking policy.

```json
{
  "schema_name": "gold",
  "table_name": "customers",
  "column_name": "email",
  "method": "hash",
  "exempted_roles": ["admin"]
}
```

### GET /api/masking/policies/{policy_id}

Get a specific masking policy.

### PUT /api/masking/policies/{policy_id}

Update a masking policy.

### DELETE /api/masking/policies/{policy_id}

Delete a masking policy.

## Backup

### POST /api/backup

Create a verified backup with SHA-256 checksum. Optional body:

```json
{"no_verify": false, "note": "before deploy", "keep": 10}
```

Returns: `{path, size_bytes, sha256, timestamp}`

`db_path` is optional: the warehouse file the caller means. The server answers
409 if it has another one open. `tables_counted` in the answer is how many
tables had their row counts compared with the copy.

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

Load all seeds. Body: `{"force": false, "schema_name": "seeds"}`

### GET /api/sources

List declared sources from sources.yml.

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

## Versioning

### GET /api/versions

List all warehouse versions.

### POST /api/versions

Create a new version snapshot.

### GET /api/versions/{version_id}

Get version details.

### GET /api/versions/{from_version}/diff

Diff two versions. Optional `?to_version=...` (defaults to current state).

### POST /api/versions/{version_id}/restore

Restore tables from a version.

### GET /api/versions/timeline/{table_name}

Get version history for a specific table.

## Documentation

### GET /api/docs/markdown

Generate markdown documentation for the project.

### GET /api/docs/structured

Generate structured documentation for the UI.

## Lint

### POST /api/lint

Lint SQL files. Body: `{"fix": false}`

## Git

### GET /api/git/status

Get git status: branch, dirty flag, changed files, last commit.

## Wiki

### GET /api/wiki

List all wiki pages with slugs, titles, and categories.

### GET /api/wiki/{slug}

Get a wiki page by slug. Returns title, content (markdown), and category.

## Collaboration

### WebSocket /ws/collaborate

Real-time collaboration WebSocket for concurrent file editing.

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

## Notebooks

### Various notebook endpoints

Notebook endpoints handle listing, reading, executing cells, and saving `.dpnb` files. See the FastAPI auto-generated docs at `/docs` for the full notebook API.
