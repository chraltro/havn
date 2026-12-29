# API Reference

Everything the web UI does goes through this API, and so can your own programs. `havn serve` answers on `http://localhost:3000`. The running server has the same list with every field at `http://localhost:3000/docs`, and as an OpenAPI file at `http://localhost:3000/openapi.json`. The page `/docs` loads its scripts from the internet; the file does not.

With `havn serve --auth`, send a token with each request:

```bash
curl http://localhost:3000/api/tables -H "Authorization: Bearer $HAVN_TOKEN"
```

[Authentication](auth.md#tokens) tells how to get one. **Permission** in the tables is what the user's role must have: a viewer has `read`; an editor has `read`, `write` and `execute`; an admin has those and `admin`, which covers users, secrets and policies. `none` needs no token. Without `--auth`, everything is open.

Bodies are JSON, and a field with `?` may be left out. Errors come as `{"detail": "..."}` with a status such as 400 (something wrong in the request), 403 (not allowed), 404 (not found) or 409 (something else is running, or has changed). Results are limited by [masking](masking.md) and [row policies](governance.md) in the same way as in the web UI.

## Queries and Tables

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/query` | read | Run one query that only reads. Body: `sql`, `limit?`, `offset?`, `params?` |
| GET | `/api/query/history` | read | What you ran in the last days, and the queries you have saved |
| GET | `/api/query/history/everybody` | manage_users | What everybody ran in the last days, with who |
| POST | `/api/query/history` | read | Put queries in your history without running them. Body: `queries` |
| DELETE | `/api/query/history` | read | Empty your history. Saved queries stay |
| POST | `/api/query/saved` | read | Save a query for yourself. Body: `name`, `sql`, `replace?` |
| DELETE | `/api/query/saved` | read | Delete one you saved. `?name=` |
| POST | `/api/query/explain` | read | The query plan. Body: `sql`, `params?` |
| POST | `/api/query/explain-analyze` | read | Runs the query and gives the plan with timings, as text and as a tree |
| POST | `/api/query/profile` | read | Runs the query and gives the plan with the time of each step |
| POST | `/api/query/export-csv` | read | The whole result as CSV, without a limit on rows. Body: `sql`, `params?` |
| GET | `/api/tables` | read | Tables and views: `[{schema, name, type}]`. `?schema=gold` for one schema |
| GET | `/api/tables/contents` | read | How much is in each table: rows, columns, first and last date, vouchers, when it was built or loaded, `bytes` in the warehouse file, and `made_by`, the file that makes it. Only the name where the counts are kept from you |
| GET | `/api/tables/{schema}/{table}` | read | The columns: `{schema, name, columns: [{name, type, nullable}]}` |
| GET | `/api/tables/{schema}/{table}/sample` | read | Some rows. `?limit=100&offset=0` |
| GET | `/api/tables/{schema}/{table}/drop` | administrator | What builds, loads and reads a table, to know before dropping it |
| DELETE | `/api/tables/{schema}/{table}` | administrator | Drops a table or view. Its masks and row policies are kept for a new one of the same name |
| GET | `/api/tables/{schema}/{table}/profile` | read | Empty values, distinct values, lowest, highest and average for each column |
| GET | `/api/autocomplete` | read | Names of tables and columns |

### POST /api/query

```json
{"sql": "SELECT * FROM gold.summary WHERE region = $region", "params": {"region": "US"}, "limit": 1000, "offset": 0}
```

`params` gives values to placeholders such as `$region`. They are never put into the text of the SQL, so a value cannot change the query. Numbers and booleans keep their type; turn a text into something else in the SQL, as in `$day::DATE`.

The answer is `{columns, column_types, rows, truncated, offset, limit}`. A query is stopped after 60 seconds for a viewer, 120 for an editor and 300 for an admin.

It also understands `SHOW MASKING POLICIES`, `CREATE MASKING POLICY ON ...` and `DROP MASKING POLICY <id>`.

For results from other systems, and for queries that take long, see [SQL API](sql-api.md):

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/v1/sql` | execute | Start a statement and get an id |
| GET | `/v1/sql/{statement_id}` | read | Its state |
| GET | `/v1/sql/{statement_id}/result` | read | Its rows |
| DELETE | `/v1/sql/{statement_id}` | execute | Cancel it |
| GET | `/v1/export/duckdb` | execute | A copy of the warehouse as a DuckDB file |

## Outside Tools

The data itself goes over the [PostgreSQL endpoint and the OData feed](bi-tools.md). These tell a signed-in person where they are.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/bi/connection` | read | `{username, postgres: {enabled, host, port, database, encrypted, tls, local_only}, odata: {url}}`. With the endpoint off, `postgres` is `{enabled: false}` |
| GET | `/api/bi/endpoint` | manage_users | `{on, port, cert, key, fixed_by, postgres}`: the PostgreSQL endpoint as Settings shows it. `fixed_by` says why it cannot be switched here |
| PUT | `/api/bi/endpoint` | manage_users | `{on, port, cert, key}` opens or closes the port at once and saves it in `project.yml` |
| GET | `/api/bi/tables` | read | `{tables: [{schema, name, description}]}`: the tables and views an outside tool can open, each model with its description. `_havn` is left out |
| GET | `/api/bi/powerbi.pbids` | read | A Power BI data source file for the endpoint. `?mode=DirectQuery` or `Import`. 409 when the endpoint is off |
| GET | `/api/bi/tableau.tds` | read | A Tableau data source file for one table. `?schema=gold&table=orders`. 404 for a table that does not exist, 409 when the endpoint is off |
| GET | `/odata/` | read | The [OData feed](bi-tools.md#the-odata-feed): the tables and views the person may read |
| GET | `/odata/$metadata` | read | Their columns and types, as CSDL |
| GET | `/odata/{name}` | read | The rows of one, `name` being `schema_table`. `$select`, `$filter`, `$orderby`, `$top`, `$skip`, `$count=true` |
| GET | `/odata/{name}/$count` | read | The number of rows, as plain text |

## Models

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/models` | read | The models. `?select=` takes a [selector](transforms.md#selecting-models), but not `state:` |
| GET | `/api/models/workbench` | read | What the editor shows for the model in `?path=` |
| GET | `/api/models/{model_name}/columns` | read | Columns and types from the last build |
| GET | `/api/models/{model_name}/explain` | execute | The query plan. `?analyze=true` runs the query |
| GET | `/api/models/{model_name}/notebook-view` | read | SQL, sample rows and dependencies in one answer |
| POST | `/api/models/create` | write | Make a model file. Body: `name`, `schema_name?`, `materialized?`, `sql?`, `language?` (`sql` or `python`) |
| POST | `/api/models/preview-python` | write and execute | Run a Python model and get its first rows, without saving. Body: `path`, `content?`, `limit?` |
| POST | `/api/transform` | execute | Build models and wait for them. Body: `targets?`, `exclude?`, `force?`, `event_time_start?`, `event_time_end?`, `defer?`, `defer_snapshot?` |
| POST | `/api/transform/start` | execute | Build in the background. Body: `targets?`, `force?` |
| POST | `/api/validate` | read | Check dependencies and settings |
| POST | `/api/check` | read | The same, and run assertions and contracts, but not unit tests |
| POST | `/api/bind` | read | Find the output columns and errors of SQL that is not saved. Body: `content`, `path?` |
| POST | `/api/sql/ctes` | read | The `WITH` parts of a query, with a preview query for each. Body: `content`, `line?` |
| POST | `/api/format-sql` | read | Format SQL. Body: `sql` |
| POST | `/api/diff` | read | Compare what the SQL gives with the tables. Body: `targets?`, `target_schema?`, `full?`, `mode?` (`all`, `changed` or `single`). Rows that changed are found by the key of the model (`primary_key`, or `key_problem`), `changed_columns` has `{column, rows}`, and `sample_before` has what those columns held in each row of `sample_modified` |
| GET | `/api/macros` | read | Macros that SQL can use |

### POST /api/transform

`targets` and `exclude` are the same selectors as for `havn transform`. `"gold.orders"` is that one model.

```json
{"targets": ["state:modified+"], "exclude": ["tag:expensive"], "force": false}
```

A selector that matches nothing gives 400 with its name, because a typing error would otherwise look like "everything is up to date". If other selectors matched, the build goes on and the answer tells about it:

```json
{"results": {"gold.orders": "built"}, "warnings": ["Unknown selector method 'taggg'."]}
```

### GET /api/models/workbench

`?path=transform/silver/orders.sql`, a path from the project folder. 404 if there is no model in the file. The answer has `model`, `materialized`, `description`, `upstream` and `downstream` (the nearest, each with its `path`), `downstream_all` (all of them, nearest first), `columns` (name, type from the last build, `@col` description), `checks` (each `@assert` and `@grain` with its latest `passed`, `detail` and `checked_at`, and `failing_sql`, a query for the rows that fail, or `null` for `row_count` checks), the last 10 `runs`, and `state` (`built`, `last_run_at`, `row_count`, `changed_since_build`).

## Lineage and Renaming

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/dag` | read | Models and what they read, as nodes and edges |
| GET | `/api/dag/full` | read | The same with seeds, sources, ingest scripts and exposures. `package` on a model is the package it comes from, or `null` |
| GET | `/api/dag/orchestration` | read | The graph that the job editor shows |
| GET | `/api/lineage` | read | Where each column comes from, for all models |
| GET | `/api/lineage/{model_name}` | read | The same for one model: `{model, columns, depends_on}` |
| GET | `/api/impact/{model_name}` | read | What a change to a model touches, and in `uses` who sees it. `?column=` for one column |
| GET | `/api/used-by` | read | `?table=gold.orders`, several times for several. `downstream` models, and `uses`: dashboards, reports (with `write`), saved answers, metrics, exports, notebooks and exposures, each with `through`, the model further down that it reads |
| GET | `/api/rename/references` | read | Every place a column is written. `?model=silver.customers&column=customer_id` |
| POST | `/api/rename/plan` | read | What a rename would change. Writes nothing. Body: `model`, `column`, `new_name`, `force?` |
| POST | `/api/rename/apply` | write | Rename in every file, or in none. Body as above, with `hashes?` |

`references` answers `{model, column, sites, blocked, models}`, with a range of characters for each place, and the places havn cannot see through in `blocked`. `plan` adds `edits` and `files`; each file has the new `content` and the `file_hash` of what is on disk now. Give the hashes to `apply`:

```json
{"model": "silver.customers", "column": "customer_id", "new_name": "cust_id",
 "hashes": {"transform/silver/customers.sql": "a1b2c3"}}
```

It answers 409 when a file has changed since the plan, and 400 when the rename is refused. `plan` tells about a refusal as `{error}` with empty `edits`. [Refactoring](refactoring.md) explains what blocks a rename.

## Files

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/files` | read | The files of the project as a tree |
| GET | `/api/files/{file_path}` | read | The content of one file |
| PUT | `/api/files/{file_path}` | write | Save or make a file. Body: `content`, `expected_hash?`, `create_only?` |
| PUT | `/api/files` | write | Save several files, all or none. Body: `files` |
| POST | `/api/files/{file_path}/move` | write | Move or rename. Body: `destination` |
| GET | `/api/file-versions` | read | Earlier versions of a file, newest first: each save, and the commits that changed it. Query: `path` |
| GET | `/api/file-versions/{version}` | read | The text of one of them. Query: `path` |
| DELETE | `/api/files/{file_path}` | write | Delete. `?drop_object=true` also drops the table or view of a model |
| POST | `/api/upload` | execute | Upload a file to `data/`, as the form field `file` |

Files that can be saved are `.sql`, `.py`, `.yml`, `.yaml`, `.dpnb`, `.csv`, `.md` and `.sqlfluff`.

`PUT /api/files` compares every file with its `expected_hash` before it writes any, and puts back what it has written if a later one fails. It answers 409 with `{conflict, stale, current_hashes}` when a file has changed.

```json
{"files": [{"path": "transform/silver/customers.sql", "content": "SELECT 1", "expected_hash": "a1b2c3"}]}
```

## Running Pipelines

Only one of these runs at a time in a project. Starting another gives 409, or `"status": "already_running"` from the endpoints that end in `/start`.

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/run` | execute | Run one script and wait. Body: `script_path`, `force?` |
| POST | `/api/run/start` | execute | Run one script in the background |
| POST | `/api/exports/preview` | execute | What an [export script](pipelines.md#export-scripts) would produce, without producing it. Body: `script_path`, `source?` |
| GET | `/api/exports/previews/{token}/{file}` | execute | A PDF, picture or web page from a preview, for the user who made it |
| POST | `/api/pipeline/start` | execute | Run ingest, transform and export in the background. Body: `steps?`, `force?` |
| GET | `/api/streams` | read | The [streams](pipelines.md) in `project.yml` |
| POST | `/api/stream/{stream_name}/start` | execute | Start a stream in the background. `?force=true` |
| POST | `/api/stream/{stream_name}` | execute | Run a stream and wait |
| GET | `/api/stream/{stream_name}/events` | execute | Older: start a stream and follow it in one request |
| GET | `/api/stream/events` | read | Follow what is running, as server-sent events. `?from_event=0` |
| GET | `/api/stream/active` | read | What is running now |
| POST | `/api/stream/cancel` | execute | Stop what is running |
| GET | `/api/history` | read | What has run. `?limit=50`; `&skipped=false` leaves out models found unchanged |
| GET | `/api/history/runs` | read | The same, one row per run, with the job or stream (`name`), `trigger`, `started_by`, `started_at` and `planned_for` |
| GET | `/api/history/runs/{pipeline_run_id}` | read | The models of one run |
| GET | `/api/history/runs/{pipeline_run_id}/comparison` | read | A run next to the one before it |

### GET /api/stream/events

Sends everything from event number `from_event`, then each new event, until the run ends with `complete`. When nothing happens, `: keepalive` comes every 15 seconds. As in the run history, row counts and error texts are kept back for a table a mask or a row policy applies to.

### GET /api/stream/active

`{running, operation, operation_label, stream_name, started_at, total_events, finished, status, duration_seconds}`. A run without a sign of life for 10 minutes is no longer shown as running.

### POST /api/stream/cancel

No new script or model starts. A script that is running is stopped and gets the status `skipped` with the error "Cancelled while running". A model that is being built is broken off within a second or so and gets the status `cancelled`; its table is as it was before the build. The run's `complete` event, with the status `cancelled`, comes when nothing is running any more, and only then can something else start. A script that cannot be interrupted, because it waits in a long call or runs in a process of its own, holds the run until it returns.

## Jobs and Schedules

See [Orchestration Jobs](orchestration-jobs.md) and [Scheduler](scheduler.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/jobs` | read | The jobs, with the last and next run. `?streams=true` adds the streams, with `kind` `stream` |
| POST | `/api/jobs` | write | Make a job. Body: `name` and the fields of the job file |
| POST | `/api/jobs/plan` | read | What targets would run, before a job is saved. Body: `targets`, `exclude?`, `resolve?` |
| GET | `/api/jobs/{name}` | read | One job |
| PATCH | `/api/jobs/{name}` | write | Change the fields you send |
| DELETE | `/api/jobs/{name}` | write | Delete it |
| GET | `/api/jobs/{name}/plan` | read | What it would run |
| POST | `/api/jobs/{name}/run` | execute | Start it. `?force=true` also builds models that have not changed |
| GET | `/api/jobs/{name}/history` | read | Its runs. `?limit=` |
| GET | `/api/job-runs` | read | Runs of all jobs. `?job=&limit=` |
| GET | `/api/job-runs/{run_id}` | read | One run with its steps |
| POST | `/api/job-runs/{run_id}/cancel` | execute | Stop it |
| GET | `/api/step-preview/{schema_name}/{table_name}` | read | Some rows of the table a step has built. `?limit=10` |
| GET | `/api/scheduler` | read | Streams with a schedule, their next run, and the project's time zone |
| GET | `/api/scheduler/starts` | read | Everything that starts by itself, with time, time zone and last run, and the tables no schedule refreshes (`standing_still`). Reports need write |
| GET | `/api/scheduler/history` | read | What the scheduler has started, missed and skipped. `?limit=&name=&status=`. `?not_run=true` gives those that wait, were skipped, missed or stopped, with the reason |

## Quality

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/assertions` | read | The latest result of every assertion. `?limit=100` |
| GET | `/api/assertions/{model_name}` | read | The same for one model |
| GET | `/api/profiles` | read | Row counts, empty and distinct values, for all models |
| GET | `/api/profiles/{model_name}` | read | The same for one model |
| GET | `/api/freshness` | read | Models that are too old. `?max_hours=24`, `include_sources`, `source_min_rows` |
| GET | `/api/contracts` | read | The [contracts](contracts.md) of the project |
| POST | `/api/contracts/run` | read | Run them and wait |
| POST | `/api/contracts/run/start` | execute | Run them in the background |
| GET | `/api/contracts/history` | read | Earlier results |
| GET | `/api/contracts/{model_name}/history` | read | Earlier results for one model |
| GET | `/api/unit-tests` | read | The [unit tests](unit-tests.md), and files that could not be read |
| GET | `/api/unit-tests/example` | read | A test to fill in for `?model=`, with the model's own tables and columns: `path`, `content` |
| POST | `/api/unit-tests/run` | execute | Run them, in memory. Body: `model?` |
| GET | `/api/anomalies` | read | Unusual changes in the data, with `settled_at` when a later build was usual again. `?model=&limit=` |
| GET | `/api/anomalies/{model_name}` | read | The same for one model |
| GET | `/api/anomalies/{model_name}/history` | read | The numbers behind them |
| GET | `/api/anomalies/watched` | read | What is watched: for each model how many builds it has (`builds`, `builds_needed`), the number columns whose sum and average are compared (`summed`) and those that are not (`not_summed`) |
| GET | `/api/anomalies/config` | read | The settings |
| PUT | `/api/anomalies/config` | write | Change them. Body: `enabled?`, `lookback?`, `threshold?`. See [Quality](quality.md) for what they affect |
| GET | `/api/alerts` | read | Alerts that were sent. `?limit=50` |
| GET | `/api/alerts/settings` | read | Who is told when a run fails, and what is sent. An address is given as its host only |
| PUT | `/api/alerts/settings` | admin | Save them. Body: `slack_webhook_url?`, `webhook_url?`, `on_success?`, `on_failure?`, `on_assertion_failure?`, `email_to?`, `not_started_minutes?`, `heartbeat_url?`, `heartbeat_minutes?`, `heartbeat_internal?`. An empty address removes it |
| POST | `/api/alerts/test` | execute | Send a test. Body: `channel` (`slack`, `webhook`, `email` or `log`), `slack_webhook_url?`, `webhook_url?`. Without an address the saved one is used. E-mail goes to the saved addresses |
| POST | `/api/alerts/heartbeat/test` | admin | Call the saved address of the outside watcher once |
| PUT | `/api/mail/settings` | admin | Save the mail server that reports and alerts use. Body: `host`, `port`, `encryption` (`starttls`, `tls` or `none`), `from_address`, `username?`, `password?`. An empty `host` removes it. The password goes to `.env`. A new host takes a new password |
| POST | `/api/mail/test` | admin | Send a test through it. Body: `to` |
| POST | `/api/lint` | execute | Check the SQL files. `?fix=true` also corrects them |
| GET | `/api/lint/fixes` | write | What a fix would change in each file. Changes nothing |
| POST | `/api/lint/start` | execute | The same in the background |
| POST | `/api/lint/file` | write | Check one file. Body: `path`, `fix?`, `content?` |
| GET | `/api/lint/config` | read | The content of `.sqlfluff` |
| PUT | `/api/lint/config` | write | Save it. Body: `content` |
| DELETE | `/api/lint/config` | write | Delete it, and go back to the defaults |

## Sentinel

See [Sentinel](sentinel.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/sentinel/check` | read | Look for changes in the sources now |
| GET | `/api/sentinel/sources` | read | The sources, whether each exists, when it was last checked (`checked_at`), how many `changes` that found and whether one is `breaking` |
| GET | `/api/sentinel/diffs` | read | Changes that were found. `?limit=50` |
| GET | `/api/sentinel/impacts/{diff_id}` | read | The models a change touches |
| GET | `/api/sentinel/history/{source_name}` | read | Earlier columns of a source. `?limit=20` |
| POST | `/api/sentinel/apply-fix` | write | Rename a column in one model file. Body: `model_path`, `old_name`, `new_name` |
| POST | `/api/sentinel/resolve` | write | Mark an impact as dealt with. Body: `diff_id`, `model_name` |

## Connectors and Import

See [Connectors](connectors.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/connectors/available` | read | The types there are, with their settings |
| GET | `/api/connectors` | read | The connections of the project |
| GET | `/api/connectors/health` | read | The last sync of each |
| POST | `/api/connectors/test` | execute | Try settings without saving them. Body: `connector_type`, `config` |
| POST | `/api/connectors/discover` | execute | The tables that can be fetched. Body: `connector_type`, `config` |
| POST | `/api/connectors/preview` | execute | The columns with their types and the first rows of one table, for a connector that reads a file. Body: `connector_type`, `config`, `table` |
| POST | `/api/connectors/setup` | execute | Test, write the ingest script and save |
| PUT | `/api/connectors/{connection_name}` | execute | Change settings or the schedule. Body: `config?` with only what changes, `schedule?`, `overwrite?`. `status` is `edited`, with the `change`, when the script has edits that would be lost: nothing is saved then |
| POST | `/api/connectors/regenerate/{connection_name}` | execute | Write the script again. `?dry_run=true` only gives the `change` |
| POST | `/api/connectors/sync/{connection_name}` | execute | Fetch now |
| DELETE | `/api/connectors/{connection_name}` | write | Delete the script and the settings |
| POST | `/api/import/preview-file` | execute | The first rows of an uploaded file. Body: `file_path`, from the project's folder, `target_schema?`, `target_table?`, `sheet?` of an Excel file |
| POST | `/api/import/file` | execute | Load it into a table. Same body |
| POST | `/api/import/test-connection` | execute | Try a database. Body: `connection_type`, `params` |
| POST | `/api/import/from-connection` | execute | Copy a table once. Body: `connection_type`, `params`, `source_table`, `target_schema?`, `target_table?` |
| GET | `/api/seeds` | read | The [seeds](seeds.md) |
| POST | `/api/seeds` | execute | Load them. Body: `force?`, `schema_name?` |
| GET | `/api/sources` | read | The [sources](sources.md) in `sources.yml` |
| GET | `/api/sources/freshness` | read | Whether they are fresh enough |
| GET | `/api/exposures` | read | The exposures in `exposures.yml` |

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

is a body for `POST /api/connectors/setup`. The last three fields may be left out.

### Webhooks, Polling and CDC

See [Streaming](streaming.md) and [CDC](cdc.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/webhook/{webhook_name}` | a shared secret | Receive JSON from another service into `landing.<name>_inbox` |
| POST | `/api/ingest/webhook/{source}` | execute | Receive one event into a buffer that is written in batches |
| GET | `/api/streaming/webhook/status` | read | How many events wait |
| POST | `/api/streaming/webhook/flush` | execute | Write them now |
| GET | `/api/streaming/pollers` | read | Connections that can be polled, and how far they have come |
| POST | `/api/streaming/pollers/{connector_name}/start` | execute | Poll once |
| POST | `/api/streaming/pollers/{connector_name}/poll-once` | execute | Poll once and wait |
| GET | `/api/cdc` | read | How far each connector has come |
| GET | `/api/cdc/{connector_name}` | read | The same for one connector |
| POST | `/api/cdc/{connector_name}/reset` | write | Forget it, so the next sync starts over |

`/api/webhook/{webhook_name}` has no user, but needs a shared secret in the header `X-Havn-Webhook-Secret`. It is the secret of the webhook connector for that table, or set it as `HAVN_WEBHOOK_SECRET_<NAME>` for one webhook, or `HAVN_WEBHOOK_SECRET` for all. `HAVN_WEBHOOK_OPEN=true` turns the check off; use it only on your own computer. A body can have 5 MB.

## Live Models

See [Live Models](live-models.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/live/status` | read | State, delay and events per second for each live model |
| GET | `/api/live/events` | read | Refreshes as they happen, as server-sent events. `?after=&max_idle=` |
| POST | `/api/live/start` | execute | Start refreshing |
| POST | `/api/live/stop` | execute | Stop |
| POST | `/api/live/models/{model}/pause` | execute | Pause one model |
| POST | `/api/live/models/{model}/resume` | execute | Go on with it |
| POST | `/api/live/models/{model}/refresh` | execute | Refresh it now |
| POST | `/api/live/sources/{source}/advance` | execute | Tell that rows have been added to a landing table |

## Metrics and Ask

See [Semantic Layer](semantic-layer.md) and [Ask](ask.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/semantic/metrics` | read | The metrics in `metrics/`, and files that could not be read |
| POST | `/api/semantic/query` | read | The numbers. Body: `metric`, `dimensions?`, `grain?`, `start?`, `end?`, `limit?` |
| POST | `/api/semantic/compile` | read | Only the SQL. Same body |
| GET | `/api/ask/status` | read | Whether a language model is set up |
| POST | `/api/ask` | read | Answer a question. Body: `question`, `history?`, `exploratory?`, `summarize?` |
| GET | `/api/ask/conversations` | read | What you asked in the last days, without the numbers |
| DELETE | `/api/ask/conversations` | read | Forget what you asked |
| POST | `/api/ask/accept-metric` | write | Save a suggested metric. Body: `definition`, `path?` |
| POST | `/api/ask/eval` | read | Test questions with known answers. Body: `paths?` |

## Dashboards

See [Dashboards and Sharing](dashboards-sharing.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/dashboards` | read | All dashboards |
| POST | `/api/dashboards` | write | Make one. Body: `name`, `description?`, `template_id?` |
| GET | `/api/dashboards/templates` | read | Dashboards marked as templates |
| POST | `/api/dashboards/import` | write | Make one from an export. Body: `dashboard`, `widgets` |
| GET | `/api/dashboards/{dashboard_id}` | read | One dashboard with its widgets |
| PUT | `/api/dashboards/{dashboard_id}` | write | Change `name`, `description`, `layout`, `filters`, `settings` or `is_template`. A filter has `start`, `shown` (`menu`, `buttons`, `list`, `slider`), and `place` (`page` or `strip`) with `page_id?`; `ignored_by` lists the widgets that do not follow it |
| DELETE | `/api/dashboards/{dashboard_id}` | write | Delete it |
| POST | `/api/dashboards/{dashboard_id}/clone` | write | Copy it. `?name=` |
| GET | `/api/dashboards/{dashboard_id}/export` | read | The dashboard as JSON |
| GET | `/api/dashboards/{dashboard_id}/standing-still` | read | The tables behind the dashboard that no schedule refreshes |
| POST | `/api/dashboards/{dashboard_id}/widgets` | write | Add a widget. Body: `widget_type`, `position`, `chart_type?`, `title?`, `sql_query?`, `config?`, `filters?`, `cache_ttl?`, `sort_order?`, `source?`, `source_ref?`, and `id?` to bring a deleted widget back under its old id |
| PUT | `/api/dashboards/{dashboard_id}/widgets/{widget_id}` | write | Change a widget. The same fields |
| DELETE | `/api/dashboards/{dashboard_id}/widgets/{widget_id}` | write | Remove a widget |
| PATCH | `/api/dashboards/{dashboard_id}/widgets/positions` | write | Move widgets. Body: `positions` |
| PATCH | `/api/dashboards/{dashboard_id}/widgets` | write | Change several widgets in one step: all of them, or none when one cannot be. Body: `changes` |
| DELETE | `/api/dashboards/{dashboard_id}/pages/{page_id}` | write | Delete a page with everything on it |
| POST | `/api/dashboards/{dashboard_id}/undo` | write | Take back the last change, in whichever view it was made. Body: `sure?`. For a step made in the simple view or by somebody else, `ask` says what it is, and nothing is changed before `sure` |
| POST | `/api/dashboards/{dashboard_id}/redo` | write | Make the change that was taken back again. Body: `sure?` |
| GET | `/api/dashboards/{dashboard_id}/checked` | read | Who has checked the numbers, and whether they are still worked out the same way |
| PUT | `/api/dashboards/{dashboard_id}/checked` | write | Put your name to the numbers, or take the name away. Body: `checked` |
| POST | `/api/dashboards/{dashboard_id}/preview` | write | What a widget that is not saved will show on the dashboard. Body: `widget_type`, `sql_query`, `config?`, `source?`, `source_ref?`, `filters?`, `parameters?`, `period?` |
| GET | `/api/dashboards/{dashboard_id}/widgets/{widget_id}/source` | write | The query behind a widget, also where it shows an answer or a metric, as `sql`, and the tables it reads with the file of each model, as `models` |
| POST | `/api/dashboards/{dashboard_id}/widgets/{widget_id}/query` | read | Run the query of one widget. Body: `filters?`, `parameters?`, `timeout?`, `drill?` (the marks that were pressed, as `[{column, value}]`: the widget as the steps in its `config.drill_down.by` divide it), `draft?` (`widget_type`, `chart_type`, `rows`, `along`, `rest`, `split`: the widget as it would be with these, without saving them). `adds` in the result names the columns whose rows are parts of one sum |
| POST | `/api/dashboards/drill-choices` | write | The columns a chart can be opened by when a mark is pressed. Body: `sql_query`, `parameters?`. `problem` says why there are none |
| POST | `/api/dashboards/{dashboard_id}/query-batch` | read | Run all of them, or those in `widgets?`. Body: `filters?`, `parameters?`, `fresh?`. Each result has `duration_ms` and `read_at` |
| POST | `/api/dashboards/{dashboard_id}/widgets/{widget_id}/rows` | read | The rows behind a mark, at most 1000. Body: `mark` (`{column, value, also?}`, where `also` has the other names of a line in a table), `filters?`, `parameters?`, `period?` |
| GET | `/api/dashboards/{dashboard_id}/filters/{filter_id}/options` | read | What a filter can be set to: `options`, or `low` and `high` for a range |
| DELETE | `/api/dashboards/{dashboard_id}/cache` | write | Forget saved results |
| GET | `/api/relations` | read | The relations between tables, from `relations.yml` |
| PUT | `/api/relations` | write | Save them. Body: `relations`, `columns`, `stamp?` (from the GET, so that nobody else is written over) |
| POST | `/api/relations/suggest` | write | Relations that seem to be there, tried on the data |

### Sharing

A shared dashboard is a page at `/p/<key>`, where the key is the id of a link for people who sign in, or the secret of a public link. Other websites can show it in a frame if `sharing.embed.allowed_origins` lists them.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/dashboards/{dashboard_id}/shares` | write | The links to a dashboard |
| POST | `/api/dashboards/{dashboard_id}/shares` | write; admin for a public link | Make a link. Body: `mode`, `label?`, `expires_at?`, `expires_in_days?`, `view_as_user?`, `view_as_role?` |
| GET | `/api/shares` | write | All links |
| PATCH | `/api/shares/{share_id}` | write; admin for a public link | Change when it ends. Body: `expires_at?`, `expires_in_days?`, `clear_expiry?` |
| DELETE | `/api/shares/{share_id}` | write; admin for a public link | Stop it |
| GET | `/api/published/{key}` | none for a public link, else read | The dashboard, without its SQL |
| POST | `/api/published/{key}/query` | as above | The numbers. Body: `filters?`, `parameters?`, `widget_ids?` |
| POST | `/api/published/{key}/filters/{filter_id}/options` | as above | The choices in a filter |

### Reports

Only the owner of a report or an admin can change, send or preview it.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/reports/capabilities` | write | Whether the server can send mail and draw charts, PDF and PNG |
| GET | `/api/reports` | write | All reports |
| POST | `/api/reports` | write | Make one. Body: `name?`, `dashboard_id?`, `widget_id?`, `schedule?`, `enabled?`, `recipients?`, `formats?`, `filters?`, `parameters?`, `condition?`, `subject?`, `message?` |
| GET | `/api/reports/{report_id}` | write | One report |
| PUT | `/api/reports/{report_id}` | write | Change it. The same fields |
| DELETE | `/api/reports/{report_id}` | write | Delete it |
| POST | `/api/reports/{report_id}/send` | write | Send it now. `?force=true` sends even if its condition is not met |
| POST | `/api/reports/{report_id}/preview` | write | Make it without sending |
| GET | `/api/reports/{report_id}/render` | write | Download it. `?format=pdf`, `png` or `html` |

## Notebooks

`{name}` is the name without `.dpnb`, or a path from the project folder. See [Notebooks](notebooks.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/notebooks` | read | All notebooks |
| POST | `/api/notebooks/create/{name}` | write | Make one. `?title=` |
| GET | `/api/notebooks/open/{name}` | read | Its content |
| POST | `/api/notebooks/save/{name}` | write | Save it. Body: `notebook` |
| POST | `/api/notebooks/run/{name}` | execute | Run all cells |
| POST | `/api/notebooks/run-cell/{name}` | execute | Run one cell. Body: `source`, `cell_type?`, `cell_id?`, `reset?` |
| POST | `/api/notebooks/promote-to-model` | write | Make a model from SQL. Body: `sql_source`, `model_name`, `target_schema?`, `description?`, `overwrite?` |
| POST | `/api/notebooks/model-to-notebook/{model_name}` | write | Make a notebook from a model |
| POST | `/api/notebooks/debug/{model_name}` | write | Make a notebook to find out why a model failed |

## Versions, Rewind and Backups

See [Versioning](versioning.md). Snapshots (`havn snapshot`) are only on the command line.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/versions` | read | All versions |
| POST | `/api/versions` | write | Save one now. It has no body, so a description can only be given with `havn version create --desc` |
| GET | `/api/versions/{version_id}` | read | One version with its tables |
| GET | `/api/versions/{from_version}/diff` | read | Compare with `?to_version=`, or with the data as it is now |
| POST | `/api/versions/{version_id}/restore` | write | Go back to it |
| GET | `/api/versions/timeline/{table_name}` | read | One table through all versions |
| GET | `/api/rewind/runs` | read | Runs that Rewind has saved. `?limit=` |
| GET | `/api/rewind/snapshots` | read | What was saved. `?limit=` |
| GET | `/api/rewind/snapshots/{run_id}` | read | What was saved in one run |
| GET | `/api/rewind/sample/{run_id}/{model_name}` | read | Some rows. `?limit=` |
| GET | `/api/rewind/downstream/{model_name}` | read | The models that read this one |
| POST | `/api/rewind/restore` | execute | Put a model back. Body: `run_id`, `model_name`, `cascade?` |
| GET | `/api/rewind/holds` | read | The tables builds leave alone, and who put them back |
| GET | `/api/rewind/builders/{model_name}` | read | The scheduled jobs that build a model |
| POST | `/api/rewind/release` | execute | Let builds write a restored table again. Body: `model_name` |
| POST | `/api/rewind/gc` | execute | Delete what is too old |
| GET | `/api/backups` | read | All backups |
| GET | `/api/backup/nightly` | read | `{supported, nightly, at, keep, running, next, problem}`. `problem` says why the last night was skipped |
| PUT | `/api/backup/nightly` | manage_users | `{nightly, at, keep}`, saved in `project.yml` |
| POST | `/api/backup` | write | Make one. Body: `note?`, `verify?`, `db_path?` |
| POST | `/api/backup/verify` | read | Check one. `?path=` |
| POST | `/api/backup/restore` | manage_users | Go back to one while the server runs. Body: `backup_path`. The tables become what they were; people, masks, dashboards and the list of runs stay. Answers with `kept`, the backup taken of the warehouse as it was a moment before. 409 while something runs |
| GET | `/api/backup/restored` | read | The last time somebody went back to a backup, within three days: `at`, `by`, `backup`, `taken` |
| POST | `/api/backup/cleanup` | write | Delete old ones. `?keep=10` |

`POST /api/backup` needs a body, but it can be `{}`. `db_path` is the warehouse file the caller means. The server answers 409 if it has another one open. `tables_counted` in the answer is how many tables had their row counts compared with the copy.

## Git, Pull Requests and Branches

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/git/status` | read | Branch, changed files and last commit. `{is_git_repo: false}` when there is no repository. `masked` on a file that a masked table was loaded from |
| GET | `/api/git/log` | read | Commits. `?limit=20` |
| GET | `/api/git/diff` | read | Changed lines: `diff` as text, and `files` with `path`, `status`, `added`, `removed` and `patch`. `?file=&staged=false`. A new file is all new lines. The lines of a file with values that are masked for you are left out (`withheld`) |
| GET | `/api/git/commits/{commit}` | read | One commit: message, author, date, and `files` with their lines |
| GET | `/api/git/branches` | read | Branches: `[{name, is_current, is_remote, is_default}]` |
| GET | `/api/git/remote` | read | The address of the remote |
| GET | `/api/git/stash` | read | Changes put aside |
| POST | `/api/git/init` | write | Make the project a repository. Body: `initial_branch?` |
| POST | `/api/git/stage` | write | Choose files for the next commit. Body: `files` |
| POST | `/api/git/unstage` | write | Take them out again. Body: `files` |
| POST | `/api/git/commit` | write | Commit. Body: `message` |
| POST | `/api/git/undo` | write | Take a commit back with a new commit. Body: `commit`. 400 when its lines have changed since |
| POST | `/api/git/pull` | write | Body: `remote?`, `branch?`. Answers how many `commits` came |
| POST | `/api/git/push` | write | Body: `remote?`, `branch?`. Answers how many `commits` went |
| POST | `/api/git/branch` | write | Make a branch. Body: `name`, `checkout?` |
| DELETE | `/api/git/branch` | write | Delete a branch. `?name=` |
| POST | `/api/git/checkout` | write | Change branch. Body: `branch` |
| POST | `/api/git/stash` | write | Put changes aside. Body: `message?` |
| POST | `/api/git/stash/pop` | write | Take them back |
| POST | `/api/git/discard` | write | Throw changes away. Body: `files` |

The [pull requests](pull-requests.md) inside havn:

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/prs` | read | All of them. `?status=open`, `merged` or `closed` |
| POST | `/api/prs` | write; admin without approval | Make one. Body: `title`, `base_ref`, `head_ref`, `description?`, `author?`, `require_approval?` |
| GET | `/api/prs/state-status` | read | Whether there are changes to them in git that are not committed or pushed |
| GET | `/api/prs/{pr_id}` | read | One of them |
| PATCH | `/api/prs/{pr_id}` | write; admin to change the approval rule | Change `title`, `description` or `require_approval` |
| GET | `/api/prs/{pr_id}/review` | read | Everything the **Ship** page shows |
| GET | `/api/prs/{pr_id}/diff` | read | The files that differ, and in `changes` their lines, as in `/api/git/diff` |
| GET | `/api/prs/{pr_id}/lineage-impact` | read | The models the change touches |
| GET | `/api/prs/{pr_id}/review-prompt` | read | A text for an AI assistant |
| GET | `/api/prs/{pr_id}/build` | read | The last build |
| POST | `/api/prs/{pr_id}/build` | execute | Build the branch and compare the data |
| GET | `/api/prs/{pr_id}/comments` | read | Comments |
| POST | `/api/prs/{pr_id}/comments` | write | Add one. Body: `body`, `author?`, `comment_type?`, `file?`, `line?` |
| POST | `/api/prs/{pr_id}/ai-review` | write | Keep an AI review. Body: `text`, `author?`. A row that starts with `path:line:` becomes a comment on that line |
| POST | `/api/prs/{pr_id}/approve` | write | Approve. Body: `reviewer?`, `reason?` |
| POST | `/api/prs/{pr_id}/request-changes` | write | Ask for changes. Same body |
| POST | `/api/prs/{pr_id}/merge` | execute | Merge. Body: `user?` |
| POST | `/api/prs/{pr_id}/undo` | execute | Take a merged change out of the base branch, with a new commit. Body: `user?` |
| POST | `/api/prs/{pr_id}/close` | write | Close without merging. Body: `user?` |

With sign-in on, the name of the author or reviewer is always the user who signed in.

[Branch warehouses](branches.md) need `branches.enabled` in `project.yml`:

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/branch` | read | The branch and its warehouse |
| GET | `/api/branch/numbers` | read | Which branch the tables come from |
| PUT | `/api/branch/own-warehouse` | write | Give each branch a warehouse of its own, or keep one for all. Body: `enabled` |
| GET | `/api/branch/status` | read | What is built on the branch, and what is read from the base |
| POST | `/api/branch/build` | execute | Build what the branch has changed. Body: `force?`, `prune?`, `plan?` |
| POST | `/api/branch/diff` | read | Compare the data with the base. Body: `models?`, `full?` |
| GET | `/api/branch/list` | read | Branch warehouses on disk |

## Deploy and Environments

See [Environments](environments.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/environment` | read | The active environment and the others |
| PUT | `/api/environment/{env_name}` | write | Change it |
| GET | `/api/deploy/targets` | read | Where you can deploy to, and which ref by default |
| GET | `/api/deploy/plan` | read | The models that `?env=prod&ref=main` would build, in order: `{env, ref, commit, models}`. Changes nothing |
| POST | `/api/deploys` | execute | Deploy in the background. Body: `env`, `ref`, `pr_id?` |
| GET | `/api/deploys` | read | Deploys so far. `?pr_id=&limit=` |
| GET | `/api/deploys/{deploy_id}` | read | One deploy |
| POST | `/api/deploys/{deploy_id}/restore` | execute | Undo a deploy that was cut short |

`targets` answers `{environments: [{name, active, production, database, exists}], default_ref}`. Without `environments:` in `project.yml` there is one environment, `default`.

A deploy is `{id, env, ref, commit, pr_id, deployed_by, status, started_at, finished_at, duration_ms, models, results, failed, version_id, restored, error, restorable}`. `status` is `running`, `success`, `up_to_date`, `rolled_back` or `error`. `failed` has `{status, error}` for each model that was not built. `restorable` is true when the server was restarted during the deploy and the data from before it is still there. `restore` puts that data back and answers with the status `rolled_back`, or with 409 when there is nothing to restore or another deploy is running. **Home** shows such deploys under "Needs attention".

## Packages

See [Packages](packages.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/packages` | read | What is installed, what is `declared` in `project.yml`, and what is `missing` |
| POST | `/api/packages/install` | execute | Install all and write `havn_packages.lock`. Body: `upgrade?`. The `status` of each is `installed`, `unchanged` or `error` |

## Change Sets

Changes proposed by an agent, tested before they are used. See [Ask](ask.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/changesets` | write | All of them. `?open=true` for those not yet used |
| POST | `/api/changesets` | write | Propose one; it is tested at once. Body: `files`, `title?`, `source?`, `change_set_id?`, `verify?` |
| GET | `/api/changesets/{cs_id}` | write | Its files, the lines they change (`changes`) and the test report |
| POST | `/api/changesets/{cs_id}/verify` | write | Test it again |
| POST | `/api/changesets/{cs_id}/apply` | write | Write the files into the project, all or none |
| POST | `/api/changesets/{cs_id}/discard` | write | Throw it away |

## Users and Sign-in

See [Authentication](auth.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/auth/login` | none | Sign in: `username`, `password`. Answers `{token, username}` |
| POST | `/api/auth/new-password` | the key in the link | Choose a new password with a link from an administrator. Body: `key`, `password`. Without `password`, the answer is only who the link is for |
| PUT | `/api/auth/password` | signed in | Change your own password. Body: `password` (the one you have), `new`. Your other sessions and tokens end |
| GET | `/api/auth/tokens` | signed in | Your own [tokens for programs](auth.md#tokens-for-programs) |
| POST | `/api/auth/tokens` | signed in | Make one. Body: `name`, `days`, `password` |
| DELETE | `/api/auth/tokens/{token_id}` | signed in | Withdraw one of your tokens |
| POST | `/api/command-line` | the key in `.havn/serve.key` | Used by [commands on the same machine](auth.md#commands-and-a-running-server) |
| GET | `/api/auth/me` | any user | Who the token belongs to |
| GET | `/api/auth/status` | none | `{auth_enabled, needs_setup}` |
| POST | `/api/auth/setup` | none | Make the first user. Body: `username`, `password`, `role?`, `display_name?`, `setup_code?` |
| POST | `/api/auth/new-password` | the key in the link | Choose a new password with a link from an administrator. Body: `key`, `password`. Without `password`, the answer is only who the link is for |
| GET | `/api/users` | admin | All users, without passwords |
| POST | `/api/users` | admin | Add one. Body: `username`, `password?`, `role?`, `display_name?`, `no_python?`, `simple_only?`. Without `password` the answer has `link` (`path`, `hours`) where the person chooses one. When the simple view is off, a `password` is made instead, and is in this one answer |
| PUT | `/api/users/{username}` | admin | Change `role`, `password` or `display_name` |
| PUT | `/api/users/{username}/attributes` | admin | Replace the attributes. Body: `attributes` |
| DELETE | `/api/users/{username}` | admin | Delete the user and the user's tokens |
| GET | `/api/secrets` | admin | The names in `.env`, with masked values |
| POST | `/api/secrets` | admin | Save one. Body: `key`, `value` |
| DELETE | `/api/secrets/{key}` | admin | Delete one |
| GET | `/api/audit` | manage_users | Who did what. `?limit=100&user=&action=&resource=`. `access=true`: only who gave or took away access |

While setup is needed on a server started with `HAVN_SETUP_CODE`, the answer from `/api/auth/status` also has `"setup_code_required": true`. With `HAVN_SETUP=off`, `needs_setup` is always `false`.

`/api/auth/setup` only works when there are no users. With `HAVN_SETUP_CODE` set on the server, add `"setup_code"`; without the right code the answer is 403. With `HAVN_SETUP=off` it is always 403. See [Servers others can reach](auth.md#servers-others-can-reach).

## Masking and Governance

See [Masking](masking.md) and [Governance](governance.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/masking/methods` | read | The methods, with an example and the settings of each |
| GET | `/api/masking/policies` | write | All masking policies |
| POST | `/api/masking/policies` | admin | Add one |
| GET | `/api/masking/policies/{policy_id}` | write | One of them |
| PUT | `/api/masking/policies/{policy_id}` | admin | Change it. The fields you leave out stay |
| DELETE | `/api/masking/policies/{policy_id}` | admin | Delete it |
| GET | `/api/governance` | read | Classified columns, row policies, and personal data that reaches gold |
| GET | `/api/governance/row-policies` | admin | All row policies |
| POST | `/api/governance/row-policies` | admin | Add one. Body: `schema_name`, `table_name`, `filter_sql`, `name?`, `applies_to_roles?`, `applies_to_users?`, `exempted_roles?`, `exempted_users?`, `follow_lineage?`, `enabled?`, `description?` |
| PUT | `/api/governance/row-policies/{policy_id}` | admin | Change it |
| DELETE | `/api/governance/row-policies/{policy_id}` | admin | Delete it |
| POST | `/api/governance/preview` | admin | Run a query as another user would see it. Body: `username`, `sql`, `limit?` |

A body for a masking policy:

```json
{
  "schema_name": "gold",
  "table_name": "customers",
  "column_name": "email",
  "method": "hash",
  "method_config": {},
  "condition_column": null,
  "condition_value": null,
  "exempted_roles": ["admin"],
  "exempted_users": ["ida"]
}
```

## Performance and Resources

See [Performance](performance.md) and [Resources](resources.md). Plans and error messages can contain values from the data, so those endpoints need `write`.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/perf/summary` | read | Totals. `?days=7` |
| GET | `/api/perf/slowest` | read | The slowest models. `?days=&limit=` |
| GET | `/api/perf/trend` | read | Build time per day. `?models=&days=` |
| GET | `/api/perf/regressions` | read | Builds that took much longer than before. `?days=&model=` |
| GET | `/api/perf/advice` | read | Advice, most important first. `?model=&include_dismissed=true` |
| POST | `/api/perf/advice/state` | write | Dismiss, postpone or reopen advice. Body: `model`, `rule`, `status`, `days?`, `note?` |
| GET | `/api/perf/models/{model}` | write | Builds, plan and advice for one model |
| GET | `/api/perf/builds/{build_id}` | write | One build with its plan |
| GET | `/api/perf/diff` | write | Two builds next to each other. `?fast=&slow=` |
| GET | `/api/perf/runs` | write | Recent runs. `?limit=` |
| GET | `/api/perf/runs/{run_id}/critical-path` | read | The models that decided how long a run took |
| GET | `/api/resources` | read | What uses memory and threads now |
| GET | `/api/resources/stream` | read | The same as server-sent events |
| PUT | `/api/resources/allocation` | write | Change the limits of a category. Body: `category`, `memory_gb`, `threads`, `max_concurrent` |
| POST | `/api/resources/cancel/{task_id}` | execute | Cancel a task |
| GET | `/api/running` | read | The runs and queries of this moment, with who started each and for how long. The text of somebody else's query is for administrators |
| POST | `/api/running/{run_id}/stop` | read | Stop one of them. Your own query with read, anything else with execute |
| GET | `/api/config/currency` | read | The currency amounts are shown in |
| PUT | `/api/config/currency` | write | Write it in `project.yml`. Body: `currency` |
| GET | `/api/config/database` | read | The memory and thread limits of DuckDB |
| PUT | `/api/config/database` | write | Change them in `project.yml`. Body: `memory_limit?`, `threads?` |
| GET | `/api/circuits` | read | Scripts that failed three times in a row, which havn skips for a minute before it tries again |
| POST | `/api/circuits/{name}/reset` | execute | Let one run again at once |

## Health and Metrics

See [Observability](observability.md) and [Telemetry](telemetry.md).

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/health` | none | `{"status": "ok"}` as long as the server answers |
| GET | `/api/health` | none | Health check for a monitor |
| GET | `/api/health/details` | read | The same with names and times |
| GET | `/metrics` | a token from `telemetry.prometheus`, or read | Numbers for Prometheus. 404 until it is turned on |
| GET | `/api/metrics` | read | Models by status, average build time, rows, size of the warehouse, slowest models |
| GET | `/api/metrics/models` | read | Numbers for each model |
| GET | `/api/metrics/slow-queries` | read | Queries that took five seconds or more. `?limit=` |
| GET | `/api/home` | read | Everything on the **Home** page |
| POST | `/api/home/dismiss` | write | Put an entry of `attention` away until it goes wrong again, or bring it back. Body: `key`, `dismissed` (default true). Gives the same as `GET /api/home` |
| GET | `/api/overview` | read | An older summary: schemas, tables, rows, recent runs and connectors |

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

### GET /api/home

- `project_name`, `is_sample`, `has_data`
- `tiles.models`: `total`, `changed`, `never_built`, `up_to_date`
- `tiles.checks`: `passed`, `failed`, `warned`, `contracts_failed`, from the latest result of each check that is still in its model
- `tiles.last_run`: the latest run
- `tiles.warehouse`: `size_bytes` and `last_backup`
- `attention`: up to 25 items `{kind, severity, title, subject, detail, at, path, sql}`, errors first. `kind` is `build`, `assertion`, `contract`, `freshness`, `anomaly` or `answer` (a saved answer with a check that does not hold, as the simple view shows it), or one of `config`, `deploy`, `held` and `backup`, which have no `key` and cannot be put away. A failure of a file that is gone is left out. `sql` gives the rows that fail a check
- `dismissed`: the entries somebody has put away, with `dismissed_by`
- `attention_total`: how many there are without the limit of 25
- `runs`: the runs of the last 24 hours, oldest first
- `steps`: how many scripts and models a run takes: `ingest`, `transform`, `export`
- `layers`: `[{schema, models: [{name, full_name, path, status, ...}]}]`. `status` is `failing`, `blocked`, `changed`, `never_built`, `fresh` or `source`

## Documentation and the Wiki

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/docs/markdown` | read | Documentation of the project's own tables as Markdown |
| GET | `/api/docs/structured` | read | The same, as the **Docs** page shows it |
| GET | `/api/wiki` | none | The pages of this wiki |
| GET | `/api/wiki/{slug}` | none | One page: title, Markdown and category |
| GET | `/api/wiki/search/{query}` | none | Pages with a word in them |

## Working Together

Several people can work in one query session.

| Method | Path | Permission | What it does |
|---|---|---|---|
| GET | `/api/sessions` | read | Open sessions |
| POST | `/api/sessions` | write | Open one. Body: `name?` |
| GET | `/api/sessions/{session_id}` | read | Who is there, the SQL they share, and the last 20 queries |
| DELETE | `/api/sessions/{session_id}` | write | Close it |
| POST | `/api/sessions/{session_id}/query` | read | Run a query that all can see. Body: `sql`, `user_id?` |

The WebSocket `/ws/session/{session_id}` carries cursors, changes to the SQL and messages.

## The Project and the Agent

| Method | Path | Permission | What it does |
|---|---|---|---|
| POST | `/api/project/clear-sample` | write | Turn the sample project into an empty one. It deletes the same files as [`havn clear`](cli-reference.md#havn-clear). 409 when the project has files of its own, when the warehouse holds accounts, and while something is running |
| GET | `/api/agents` | read | Coding agents that are installed on the server |

The WebSocket `/ws/agent` is the agent in the side panel. Send `{"type": "start", "agent": "claude"}`, then `{"type": "message", "message": "..."}`. The answers have the type `ready`, `chunk`, `done` or `error`.

## The Simple View

The [simple view](simple-view.md) has endpoints of its own under `/api/simple/` and `/api/wizard/`. They serve its screens only and change with them, so they are not listed here. `/openapi.json` has them.

## Related Pages

- [SQL API](sql-api.md): queries from other programs
- [Authentication](auth.md): tokens, roles and the audit log
- [CLI Reference](cli-reference.md): the same work from a terminal
