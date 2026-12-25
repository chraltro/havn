# CLI Reference

Complete reference for all `havn` CLI commands. Run `havn --help` or `havn <command> --help` for built-in help.

## Project Management

### havn init

Scaffold a new data platform project.

```bash
havn init [NAME] [--dir PATH] [--empty] [--backend duckdb|ducklake] [--from SOURCE] [--force]
```

| Argument/Flag | Default | Description |
|---------------|---------|-------------|
| `NAME` | `my-project` | Project name |
| `--dir, -d` | `./<NAME>` | Target directory |
| `--empty` | false | Create an empty project without the sample earthquake pipeline |
| `--backend` | `duckdb` | Warehouse backend: `duckdb` or `ducklake` |
| `--from` | none | Fetch a remote template: a `.zip` or `.tar.gz` URL, or `owner/repo` for GitHub |
| `--force` | false | Scaffold into a non-empty directory, adding only missing files |

Creates project structure with sample earthquake data pipeline, seeds, contracts, and notebooks.

### havn validate

Validate project structure, config, and SQL model dependencies.

```bash
havn validate [--project PATH] [--bind | --no-bind] [--schema-drift | --no-schema-drift]
```

Checks `project.yml` parsing, directory structure, stream actions, model dependencies, circular dependencies, environment variable references and each model's `@config` header. An unknown key or materialization is an error; a key that has no effect on the model's materialization (such as `incremental_strategy` on a table) is a warning. `--bind` (on when a warehouse exists) also resolves every model's SQL through the DuckDB binder, and `--schema-drift` warns when a model's output shape has moved since its last build.

### havn status

Show project health: git info, warehouse stats, last run.

```bash
havn status [--project PATH]
```

### havn context

Generate a project summary to paste into any AI assistant.

```bash
havn context [--project PATH]
```

Outputs a comprehensive markdown summary of the project including configuration, models, scripts, warehouse tables, and recent history.

### havn checkpoint

Smart git commit: stages files, auto-generates commit message.

```bash
havn checkpoint [--message TEXT] [--project PATH]
```

Automatically stages all files except `.env`, generates a descriptive commit message from changed file paths, and commits.

### havn backup

Create a verified backup of the warehouse database with SHA-256 checksum.

```bash
havn backup [--output PATH] [--no-verify] [--note TEXT] [--keep N] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--output, -o` | `_backups/` | Output path |
| `--no-verify` | false | Skip post-backup integrity check |
| `--note` | none | Attach a note to the backup manifest entry |
| `--keep` | none | Retention: keep only the last N backups, remove older ones |

A backup holds the warehouse as of one moment. The command copies the database file while holding checkpoints back, counts the rows of every table, opens the copy and compares. The counts and a SHA-256 checksum are recorded in `_backups/manifest.json`.

Only the process that has a DuckDB file open can copy it safely, so:

- With `havn serve` running, the server takes the backup and the command reports it. If the server runs with `--auth`, set `HAVN_TOKEN` to an API token of an editor or admin.
- With another process holding the warehouse, or a write that does not finish within a minute, no backup is made. The command says why and exits with status 1, so a scheduled `havn backup` that failed can be noticed.

### havn backup-list

List all tracked backups from the manifest.

```bash
havn backup-list [--project PATH]
```

### havn backup-verify

Verify the integrity of a backup file against its stored checksum.

```bash
havn backup-verify BACKUP_PATH [--project PATH]
```

The file must match its recorded checksum, open as a DuckDB database, and hold as many rows in every table as were recorded with the backup. Backups made before havn recorded row counts are checked without them.

### havn backup-restore

Restore the warehouse database from a backup.

```bash
havn backup-restore BACKUP_PATH [--project PATH]
```

## Pipeline Execution

### havn run

Run a single ingest or export script.

```bash
havn run SCRIPT [--env NAME] [--force] [--project PATH]
```

`--force, -f` re-runs a script marked `# @havn: schedule=once` even if it already succeeded.

Examples:
```bash
havn run ingest/customers.py
havn run ingest/earthquakes.dpnb
havn run export/daily_report.py
```

### havn seed

Load CSV files from seeds/ directory.

```bash
havn seed [--force] [--schema NAME] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--force, -f` | false | Reload all seeds (ignore change detection) |
| `--schema, -s` | `seeds` | Target schema |
| `--env, -e` | none | Environment override |

### havn transform

Build SQL models in dependency order.

```bash
havn transform [TARGETS...] [--force] [--sequential] [--workers N] [--env NAME] [--skip-check] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `TARGETS` | all | Specific models to build (e.g., `gold.summary`) |
| `--force, -f` | false | Rebuild all (ignore change detection) |
| `--sequential` | false | Disable parallel execution; run models one at a time |
| `--workers, -w` | 4 | Max parallel workers |
| `--env, -e` | none | Environment override |
| `--skip-check` | false | Skip pre-transform validation |

### havn jobs run

Run a job from `orchestration/` by name. A stream defined in `project.yml` runs with `havn stream NAME`.

```bash
havn jobs run NAME [--force] [--env NAME] [--project PATH]
```

Other subcommands: `havn jobs` (list), `havn jobs preview NAME`, `havn jobs history`, `havn jobs enable NAME`, `havn jobs disable NAME`.

| Flag | Default | Description |
|------|---------|-------------|
| `--force, -f` | false | Force rebuild all transforms |
| `--env, -e` | none | Environment override |

### havn lint

Lint SQL files with SQLFluff.

```bash
havn lint [--fix] [--style] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `--fix` | Auto-fix violations |
| `--style` | Also check layout, naming and capitalisation rules. Without it only the correctness rules run |

## Querying and Inspection

### havn query

Run an ad-hoc SQL query.

```bash
havn query "SQL" [--csv] [--json] [--limit N] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--csv` | false | Output as CSV |
| `--json` | false | Output as JSON |
| `--limit, -n` | 0 (all) | Max rows to return |
| `--env, -e` | none | Environment override |

### havn tables

List tables and views in the warehouse.

```bash
havn tables [SCHEMA] [--env NAME] [--project PATH]
```

### havn history

Show recent run history.

```bash
havn history [--limit N] [--all] [--project PATH]
```

Rows for models that change detection found unchanged (`skipped`) are hidden; `--all` shows them.

## Semantic Layer

Metrics are defined as YAML in the project's `metrics/` directory.

### havn metrics

List the metrics defined in `metrics/*.yml`.

```bash
havn metrics [--project PATH]
havn metrics list [--project PATH]
```

### havn metrics query

Compile a metric to SQL and run it against the warehouse.

```bash
havn metrics query NAME [--by DIM] [--grain GRAIN] [--start DATE] [--end DATE] [--limit N] [--csv] [--json] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `NAME` | required | Metric name |
| `--by` | none | Dimension(s) to group by (repeatable) |
| `--grain` | none | Time grain: `hour`, `day`, `week`, `month`, `quarter`, `year` |
| `--start` / `--end` | none | Inclusive lower / exclusive upper bound on the time dimension |
| `--limit, -n` | none | Max rows to return |
| `--csv` / `--json` | false | Output format |
| `--env, -e` | none | Environment override |

```bash
havn metrics query revenue --by region --grain month
```

### havn metrics sql

Print the SQL a metric query compiles to, without executing it.

```bash
havn metrics sql NAME [--by DIM] [--grain GRAIN] [--start DATE] [--end DATE] [--limit N] [--project PATH]
```

## AI Agents

### havn mcp

Start an MCP stdio server exposing the warehouse to AI agents.

```bash
havn mcp [--read-only] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--read-only` | false | Disable the `run_transform` tool |
| `--env, -e` | none | Environment override |

Tools exposed: `query`, `list_tables`, `describe_table`, `list_models`, `get_model`, `model_lineage`, `bind_model`, `run_history`, `list_metrics`, `query_metric`, `run_unit_tests`, `ask`, `submit_change_set`, `get_change_set`, `run_transform`.

## Data Quality

### havn check

Validate SQL models, run assertions, and run contracts.

```bash
havn check [TARGETS...] [--env NAME] [--project PATH]
```

Runs model validation, inline assertions, and YAML contracts. Exit code 1 on any failure.

### havn freshness

Check model and source freshness.

```bash
havn freshness [--hours N] [--alert] [--sources] [--source-min-rows N] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--hours, -h` | 24.0 | Max age before a model is stale |
| `--alert` | false | Send alerts for stale models |
| `--sources` | false | Add the row counts and newest timestamps from each model's `@source_freshness` directives |
| `--source-min-rows` | 0 | With `--sources`: mark a model stale if an upstream source has fewer rows than this |
| `--env, -e` | none | Environment override |

### havn profile

Show model profile statistics.

```bash
havn profile [MODEL] [--env NAME] [--project PATH]
```

Without a model name, shows summary for all models. With a model name, shows detailed column statistics.

### havn assertions

Show recent assertion results.

```bash
havn assertions [--project PATH]
```

### havn contracts

Run data contracts from the contracts/ directory.

```bash
havn contracts [TARGETS...] [--history] [--env NAME] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `TARGETS` | Contract names or model names to run |
| `--history` | Show contract history instead of running |
| `--env, -e` | Environment override |

## Model Analysis

### havn lineage

Show column-level lineage for a model.

```bash
havn lineage MODEL [--json] [--project PATH]
```

### havn impact

Analyze downstream impact of changing a model or column.

```bash
havn impact MODEL [--column NAME] [--json] [--project PATH]
```

### havn promote

Promote SQL to a transform model file.

```bash
havn promote SQL_SOURCE [--name NAME] [--schema NAME] [--desc TEXT] [--file PATH] [--overwrite] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `SQL_SOURCE` | SQL string, .sql file path, or .dpnb notebook path |
| `--name, -n` | Model name |
| `--schema, -s` | Target schema |
| `--desc, -d` | Model description |
| `--file, -f` | Output file path (auto-generated if omitted) |
| `--overwrite` | Overwrite existing file |

### havn debug

Generate a debug notebook for a failed model.

```bash
havn debug MODEL [--project PATH]
```

Creates a `.dpnb` notebook pre-populated with error info, upstream queries, and the failing SQL.

## Diff and Versioning

### havn diff

Compare model SQL output against materialized tables.

```bash
havn diff [TARGETS...] [--target SCHEMA] [--format FMT] [--rows] [--full] [--against REF] [--snapshot NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `TARGETS` | all | Models to diff |
| `--target, -t` | none | Diff all models in a schema |
| `--format, -f` | `table` | Output format: `table` or `json` |
| `--rows` | false | Include sample rows |
| `--full` | false | Show all changed rows |
| `--against` | none | Git-aware: only diff models changed vs a branch |
| `--snapshot` | none | Compare against a named snapshot |

### havn snapshot

Create and manage project snapshots.

```bash
havn snapshot create [NAME] [--project PATH]
havn snapshot list [--project PATH]
havn snapshot delete NAME [--project PATH]
```

### havn version

Manage warehouse versions (Parquet-based snapshots).

```bash
havn version <ACTION> [OPTIONS]
```

Actions:
- `create [--desc TEXT]` -- Create a named version with Parquet snapshots
- `list` -- Show all versions
- `diff [--id VERSION_ID] [--from FROM_ID]` -- Compare versions
- `restore --id VERSION_ID` -- Restore from version
- `timeline --table TABLE_NAME` -- Show table's version history
- `cleanup [--keep N]` -- Remove old versions keeping last N

## Pipeline Rewind

### havn rewind

Manage pipeline run snapshots and time travel.

```bash
havn rewind <ACTION> [OPTIONS]
```

Actions:
- `runs [--limit N] [--env NAME]` -- List recent pipeline runs
- `snapshot --run RUN_ID [--env NAME]` -- View snapshots for a run
- `sample --run RUN_ID --model MODEL [--env NAME]` -- Preview snapshot data
- `gc [--env NAME]` -- Run garbage collection on expired snapshots

### havn restore (model)

Restore a model from a pipeline snapshot.

```bash
havn restore MODEL --run RUN_ID [--cascade] [--no-cascade] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--run, -r` | required | Run ID to restore from |
| `--cascade` | true | Re-build downstream models after restore |
| `--no-cascade` | false | Only restore the specified model |

## Schema Sentinel

### havn sentinel

Monitor and manage schema changes.

```bash
havn sentinel <ACTION> [OPTIONS]
```

Actions:
- `check [--env NAME]` -- Detect upstream schema changes
- `diffs [--limit N] [--env NAME]` -- Show recent schema diffs
- `impacts --diff DIFF_ID [--env NAME]` -- Analyze impact for a diff
- `history --source SOURCE_NAME [--limit N] [--env NAME]` -- Show schema history for a source

## Connectors

### havn connect

Set up a data connector.

```bash
havn connect TYPE [OPTIONS]
```

| Flag | Description |
|------|-------------|
| `--name, -n` | Connection name (default: auto-generated) |
| `--tables, -t` | Comma-separated tables to sync |
| `--schema, -s` | Target schema (default: landing) |
| `--schedule` | Cron schedule for automatic sync |
| `--test` | Only test the connection |
| `--discover` | Only list available resources |
| `--config, -c` | JSON string or file path with params |
| `--set key=value` | Set individual parameters (repeatable) |
| `--host`, `--port`, `--database`, `--user`, `--password` | Common connection params |
| `--url`, `--api-key`, `--token`, `--path` | Additional connection params |

Available types: `postgres`, `mysql`, `csv`, `stripe`, `shopify`, `hubspot`, `google_sheets`, `rest_api`, `s3_gcs`, `webhook`, `snowflake`, `bigquery`, `redshift`

### havn connectors

Manage configured connectors.

```bash
havn connectors list [--project PATH]
havn connectors test CONNECTION_NAME [--project PATH]
havn connectors sync CONNECTION_NAME [--project PATH]
havn connectors regenerate CONNECTION_NAME [--project PATH]
havn connectors remove CONNECTION_NAME [--project PATH]
havn connectors available
```

## CDC

### havn cdc

View and manage CDC state.

```bash
havn cdc ACTION [--connector NAME] [--table NAME] [--project PATH]
```

Actions:
- `status` -- Show CDC state for all connectors
- `reset` -- Reset watermarks (requires `--connector`)

## Data Masking

### havn mask

Manage data masking policies.

```bash
havn mask add --schema S --table T --column C --method M [--exempt ROLES]
havn mask list
havn mask remove POLICY_ID
```

Methods: `hash`, `redact`, `null`, `partial`, `email`, `phone`, `credit_card`, `first_initial`, `ip_address`, `range`, `noise`, `date_shift`, `truncate`, `consistent_hash`

## Scheduling

### havn schedule

Start the cron scheduler.

```bash
havn schedule [--project PATH]
```

### havn watch

Watch for file changes and auto-rebuild.

```bash
havn watch [--project PATH]
```

## Secrets Management

### havn secrets

Manage `.env` secrets.

```bash
havn secrets list [--project PATH]
havn secrets set KEY VALUE [--project PATH]
havn secrets delete KEY [--project PATH]
```

## User Management

### havn users

Manage platform users (requires auth enabled).

```bash
havn users create USERNAME PASSWORD [--role ROLE] [--project PATH]   # password: 8+ characters
havn users create USERNAME --password-stdin [--attribute KEY=VALUE]... # password from standard input
havn users list [--project PATH]
havn users delete USERNAME [--project PATH]
```

Roles: `admin`, `editor`, `viewer`

## CI/CD Integration

### havn ci

Generate CI/CD configuration.

```bash
havn ci generate [--project PATH]    # Generate havn-ci.yml (PR data diff) and havn-base.yml (base artifact)
havn ci comment [--markdown FILE]    # Post (or update) the data-diff comment on the PR
havn ci diff-comment [--project PATH] # Post formatted diff to PR
```

## Branch Warehouses

### havn branch

A warehouse per git branch (`branches.enabled` in project.yml). See [Branch warehouses](branches).

```bash
havn branch status [--json]                    # branch, warehouse, local vs deferred, stale
havn branch build [--plan] [--force] [--no-prune] [--defer-snapshot]
havn branch diff [MODELS...] [--markdown] [--json] [--output FILE] [--full] [--exit-nonzero-on-change]
havn branch list                               # branch warehouses on disk
havn branch reset [--yes]                      # delete this branch's warehouse
havn branch clean [--dry-run]                  # delete warehouses of merged or deleted branches
```

`status`, `build` and `diff` take `--name BRANCH` (act for a branch that is not
checked out, e.g. in CI) and `--base PATH` (diff against a base file instead of
the configured base).

## Governance

### havn rls

Manage row-level security policies. Policies are admin-managed and audit logged; see [Governance](governance.md).

```bash
havn rls ACTION [--table T] [--filter SQL] [--roles R,R] [--users U,U] [--exempt R,R] [--name NAME] [--id ID] [--env NAME] [--project PATH]
```

| Argument/Flag | Default | Description |
|---------------|---------|-------------|
| `ACTION` | required | `list`, `add` or `remove` |
| `--table, -t` | none | `schema.table` the policy protects |
| `--filter, -f` | none | SQL boolean filter; can use `havn_user()`, `havn_role()`, `havn_attr('key')` |
| `--roles` | none | Comma list of roles the policy applies to |
| `--users` | none | Comma list of users the policy applies to |
| `--exempt` | `admin` | Roles exempt from the policy |
| `--name` | none | Policy name |
| `--id` | none | Policy ID (for `remove`) |
| `--env, -e` | none | Environment to use |

```bash
havn rls list
havn rls add -t silver.customers -f "region = havn_attr('region')" --roles viewer,editor
havn rls remove --id <policy-id>
```

### havn pii

Show PII classifications, including those inherited through lineage. A column is classified by a masking policy, an `@pii` tag in its model, or by being derived from a classified column (unless the model says `@declassify`).

```bash
havn pii [RELATION] [--env NAME] [--project PATH]
```

`RELATION` limits the output to one `schema.table`.

## Reports

### havn reports

List, send and preview scheduled dashboard reports. See [Dashboards and sharing](dashboards-sharing.md).

```bash
havn reports list [--env NAME] [--project PATH]
havn reports send NAME [--force] [--env NAME] [--project PATH]
havn reports preview NAME [--out FILE] [--format html|pdf|png] [--env NAME] [--project PATH]
```

| Subcommand | Description |
|------------|-------------|
| `list` | Reports with their schedule, recipients and last delivery |
| `send NAME` | Send a report now, to its configured recipients, as its owner. `--force` sends even if the report's condition is not met |
| `preview NAME` | Render a report to a local file without sending it. `--out, -o` sets the file (default `<name>.<format>`), `--format, -f` is `html` (default), `pdf` or `png` |

`NAME` is the report name or id.

## Ask and Change Sets

### havn ask

Ask a question; havn answers it from the metrics in `metrics/*.yml`. The model picks metrics, dimensions, grain, filters and a time range; havn validates that choice, compiles it with the semantic layer and runs it read-only. Only catalog metadata is sent to the model. See [Ask](ask.md).

```bash
havn ask [QUESTION...] [--continue] [--exploratory] [--summarize] [--save-suggestion] [--sql | --no-sql] [--json] [--env NAME] [--project PATH]
havn ask --eval [FILES...] [--min-accuracy FLOAT]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--eval` | off | Run question to spec eval files (default `tests/ask/*.yml`) |
| `--min-accuracy` | `1.0` | With `--eval`: exit non-zero below this accuracy (0-1) |
| `--continue, -c` | off | Refine the previous question ("now by month") |
| `--exploratory` | off | When no metric fits, try unverified exploratory SQL (needs `ai.exploratory_sql`) |
| `--summarize` | off | Summarise the result in words (sends result rows to the model; needs `ai.summarize_results`) |
| `--save-suggestion` | off | Write a suggested metric definition to `metrics/` |
| `--sql / --no-sql` | `--sql` | Print the compiled SQL |
| `--json` | off | Print the full answer as JSON |
| `--env, -e` | none | Environment to use |

### havn changes

Change sets: agent-proposed model edits, verified before they are applied.

```bash
havn changes list [--all]
havn changes show CHANGE_SET_ID [--diff]
havn changes verify CHANGE_SET_ID [--env NAME]
havn changes apply CHANGE_SET_ID [--force]
havn changes discard CHANGE_SET_ID
```

| Subcommand | Description |
|------------|-------------|
| `list` | List change sets; `--all` includes applied and discarded |
| `show` | Files and verification report; `--diff` shows the file diffs |
| `verify` | Re-run verification (through `havn serve` when it is running) |
| `apply` | Write a verified change set into the project; `--force` applies even though verification failed |
| `discard` | Discard a change set without applying it |

All accept `--project, -p`.

## Performance and Live Models

### havn perf

Performance advisor: slow models, regressions, advice, plans, critical path. Nothing is re-run to produce this. See [Performance](performance.md).

```bash
havn perf [MODEL] [--days N] [--limit N] [--regressions] [--advice] [--all] [--runs] [--critical-path] [--run ID] [--dismiss RULE [--snooze DAYS]] [--reopen RULE] [--plan | --no-plan] [--json] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `MODEL` | none | A model to show in detail, e.g. `gold.orders` |
| `--days, -d` | 7 | Look-back window in days |
| `--limit, -n` | 15 | Rows per table |
| `--regressions` | off | Only show regressions |
| `--advice` | off | Only show advice |
| `--all` | off | Include dismissed and snoozed advice |
| `--runs` | off | List recent pipeline runs |
| `--critical-path` | off | Critical path of a run (`--run`, default the latest) |
| `--run` | latest | Pipeline run id (a prefix is enough) |
| `--dismiss RULE` | none | Dismiss this advice rule for `MODEL` |
| `--snooze DAYS` | none | With `--dismiss`: snooze for this many days instead |
| `--reopen RULE` | none | Reopen a dismissed or snoozed rule for `MODEL` |
| `--plan / --no-plan` | `--plan` | Show the captured plan in model detail |
| `--json` | off | Output as JSON |

### havn live

Live models: continuous refresh from streaming ingest to gold. Run `havn live` on its own to start the runner in the foreground. See [Live models](live-models.md).

```bash
havn live [--once] [--env NAME] [--project PATH]
havn live status [--json]
havn live pause MODEL
havn live resume MODEL
havn live advance SOURCE
```

| Command | Description |
|---------|-------------|
| `havn live` | Start the runner in the foreground; `--once` runs one refresh cycle and exits |
| `status` | Live models: status, lag, events per second, last refresh |
| `pause MODEL` | Stop refreshing a live model (its downstream live models wait) |
| `resume MODEL` | Resume a paused (or failing) live model; it catches up on everything queued |
| `advance SOURCE` | Stamp rows committed to a landing table (e.g. `landing.orders`) and announce them to live models |

## Server

### havn serve

Start the web UI server.

```bash
havn serve [--port PORT] [--host HOST] [--auth] [--watch] [--schedule] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--port` | 3000 | Server port |
| `--host` | 127.0.0.1 | Server host |
| `--auth` | false | Enable authentication |
| `--watch, -w` | false | Enable file watcher for auto-rebuild |
| `--schedule, -s` | false | Enable cron scheduler |
| `--trusted-proxy` | none | Address or network of a reverse proxy whose `X-Forwarded-For` is believed; repeatable. See [Behind a reverse proxy](auth.md#behind-a-reverse-proxy) |
| `--env` | none | Environment to use |

## Version

To print the installed havn package version, use the top-level flag:

```bash
havn --version   # or: havn -V
```

The `havn version` command is a separate warehouse time-travel tool, documented under [havn version](#havn-version) above.
