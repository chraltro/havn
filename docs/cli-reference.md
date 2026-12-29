# CLI Reference

Every `havn` command. `havn --help` and `havn <command> --help` print the same options.

Most commands take `--project, -p` with the folder of the project (the current one if you leave it out), and many take `--env, -e` with an [environment](environments.md).

## With `havn serve` running

Only one process can have the warehouse open. When the server has it, the server carries the command out and the command prints what it says. The user who started the server needs nothing for this; see [Commands and a running server](auth.md#commands-and-a-running-server). Three things differ:

- A command that writes (`transform`, `run`, `seed`, `stream`, `jobs run`, `deploy` and so on) is refused while another run is in progress, as in the web UI.
- `havn transform` builds one model at a time.
- With Ctrl-C you stop watching. The server finishes the command.

These do not go through the server, and need it stopped: `havn users create` and `delete` (use **Settings**), `havn migrate`, `havn backup-restore`, `havn clear`, `havn poll start`, and `havn live` and `havn watch` in the foreground (the server runs live models itself, and watches files with `havn serve --watch`). An environment whose warehouse the server does not have open is opened directly.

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

A target directory that already has files in it (other than `.git/`) is refused. With `--force`, only the scaffold files that do not exist yet are written; existing files, `.env` and `project.yml` included, are never overwritten.

The project gets a sample pipeline with earthquake data, seeds, contracts and a notebook, and instructions for AI assistants. [Getting Started](getting-started.md) lists the files.

### havn validate

Validate project structure, config, and SQL model dependencies.

```bash
havn validate [--project PATH] [--bind | --no-bind] [--schema-drift | --no-schema-drift]
```

| Option | Default | Description |
|---|---|---|
| `--project, -p` | `.` | Project directory |
| `--bind / --no-bind` | on when a warehouse exists | Resolve every model's SQL through the DuckDB binder |
| `--schema-drift / --no-schema-drift` | `validation.schema_drift` in `project.yml` (off) | Warn when a model's output shape has moved since its last build |

Checks `project.yml` parsing, directory structure, stream actions, that every script and model named by a stream or a job in `orchestration/` exists, that no two jobs share a name, model dependencies, circular dependencies, environment variable references and each model's `@config` header: an unknown key or materialization is an error, and a key that has no effect on the model's materialization (such as `incremental_strategy` on a table) is a warning. `havn check` runs the same header checks.

With the bind pass on, each model is also created as a view in a temporary
database in memory, which has no access to the warehouse or to files. That
resolves the output types and reports **bind errors** with a line number:

```
  error gold.summary:4: bind error: Referenced column "no_such_column" not found in FROM clause!
```

The pass reads no rows and writes nothing to the warehouse. It catches wrong
arity, unknown functions, operator overload failures, missing columns
(including on upstream models that have never been built), missing struct
keys, ambiguous references, aggregation without `GROUP BY`, and set-operation
arity mismatches. It does not catch value conversions such as
`CAST(some_varchar AS INTEGER)`, which bind clean and fail at run time. See
[Data Quality](quality.md#validation-and-type-resolution).

### havn status

Show project health: git info, warehouse stats, metadata schema version, last run.

```bash
havn status [--project PATH]
```

The `metadata schema` line says whether havn's own tables are up to date, how
many migrations are pending, or that a newer havn has opened the warehouse.
It reads only; see [Upgrading](upgrading.md).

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
| `--keep` | none | Retention: keep only the last N backups (N >= 1), remove older ones |

A backup holds the warehouse as of one moment. The command copies the database file while holding checkpoints back, counts the rows of every table, opens the copy and compares. The counts and a SHA-256 checksum are recorded in `_backups/manifest.json`.

Only the process that has a DuckDB file open can copy it safely, so:

- With `havn serve` running, the server takes the backup and the command reports it. If the server runs with `--auth` and somebody else started it, set `HAVN_TOKEN` to the token of an editor or admin (see [Tokens](auth.md#tokens-for-programs)).
- With another process holding the warehouse, or a write that does not finish within a minute, no backup is made. The command says why and exits with status 1, so a scheduled `havn backup` that failed can be noticed.

### havn backup-list

List all tracked backups from the manifest.

```bash
havn backup-list [--project PATH]
```

Each file on disk is re-checked against its recorded SHA-256; one that has changed since it was taken shows `checksum mismatch` instead of `yes` under Verified.

### havn backup-verify

Verify the integrity of a backup file against its stored checksum.

```bash
havn backup-verify BACKUP_PATH [--project PATH]
```

The file must match its recorded checksum, open as a DuckDB database, and hold as many rows in every table as were recorded with the backup. Backups made before havn recorded row counts are checked without them.

### havn clear

Turn the sample project into an empty one.

```bash
havn clear [--project PATH]
```

It asks first, and then deletes **everything** in `ingest/`, `transform/`, `export/`, `macros/`, `seeds/`, `contracts/` and `notebooks/`, files of your own included, together with the sample's jobs and unit test, the warehouse with the accounts and dashboards in it, `.havn/`, `_snapshots/` and `output/`. It also writes a new `project.yml`, so connections you have added are gone. It only runs in a project whose `project.yml` says `sample: true`.

### havn backup-restore

Restore the warehouse database from a backup.

```bash
havn backup-restore BACKUP_PATH [--no-verify] [--project PATH]
```

`--no-verify` skips the check before the restore.

The backup is verified first (including its manifest checksum), copied to a temporary file beside the warehouse and swapped in with an atomic rename, so a failure part-way leaves the original warehouse and its WAL untouched. A warehouse held open by another process (such as `havn serve`) is reported as such; stop that process and retry.

## Pipeline Execution

### havn run

Run a single ingest or export script.

```bash
havn run SCRIPT [--env NAME] [--force] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--env, -e` | none | Environment override |
| `--force, -f` | false | Re-run a script marked `# @havn: schedule=once` even if it already succeeded |

Examples:
```bash
havn run ingest/customers.py
havn run ingest/earthquakes.dpnb
havn run export/daily_report.py
```

### havn ingest

Run the scripts in `ingest/` (all of them, or the ones named). Names are file stems without the extension.

```bash
havn ingest [TARGETS...] [--env NAME] [--force] [--project PATH]
```

`--force, -f` re-runs scripts marked `# @havn: schedule=once`. A failed script stops the rest.

### havn export

Run the scripts in `export/`, with the same arguments as `havn ingest`.

```bash
havn export [TARGETS...] [--env NAME] [--force] [--project PATH]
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
havn transform [TARGETS...] [--select SEL] [--exclude SEL] [--force] [--sequential] [--workers N] [--env NAME] [--skip-check] [--event-time-start TS] [--event-time-end TS] [--defer/--no-defer] [--defer-snapshot] [--unit-tests/--no-unit-tests] [--shared] [--verbose] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `TARGETS` | all | Graph selectors picking what to build |
| `--select, -s` | none | Graph selector, repeatable; the same grammar as `TARGETS`, for people coming from dbt |
| `--exclude, -x` | none | Graph selector whose matches are removed from the selection |
| `--force, -f` | false | Rebuild all (ignore change detection) |
| `--sequential` | false | Disable parallel execution; run models one at a time (independent models run concurrently by default) |
| `--workers, -w` | 4 | Max parallel workers |
| `--env, -e` | none | Environment override |
| `--unit-tests/--no-unit-tests` | the project's setting | Run the models' [unit tests](unit-tests.md#before-a-build) first and hold back a model whose test fails |
| `--skip-check` | false | No effect, and the command says so: `havn transform` runs no check before the build. Kept so that scripts which pass it still run; `havn check` is the check |
| `--event-time-start` | none | Backfill microbatch models from this event time (UTC), e.g. `2024-01-01` |
| `--event-time-end` | none | Backfill microbatch models up to this event time (UTC), exclusive |
| `--defer / --no-defer` | on when the environment declares `defer:` | Read models this warehouse has not built from the environment's defer target |
| `--defer-snapshot` | false | Defer to a consistent copy of the target, for when it is open for writing elsewhere |
| `--shared` | false | On a branch beside a server with sign-in: build into the tables everybody reads, not into the branch's own warehouse |
| `--verbose, -v` | false | Print the resolved selection and which selector matched what |

```bash
havn transform                          # everything
havn transform gold.orders              # one model
havn transform +gold.orders             # and its upstream
havn transform gold.orders+             # and its downstream
havn transform 2+gold.orders            # two hops of upstream
havn transform @silver.customers        # it, its downstream, and their upstream
havn transform 'gold.fct_*'             # wildcard (quote it)
havn transform tag:daily                # by tag
havn transform path:transform/gold/     # by path
havn transform config.materialized:incremental
havn transform state:modified+          # what changed, plus downstream
havn transform 'tag:daily,gold.*'       # comma intersects
havn transform -s tag:daily -x tag:expensive

# backfill a microbatch model over an explicit event-time range
havn transform gold.events --event-time-start 2024-01-01 --event-time-end 2024-03-01

# build one model in dev, reading its upstreams from prod
havn transform gold.orders                     # defers if the environment says to
havn transform gold.orders --no-defer          # build against dev alone
havn transform gold.orders --defer-snapshot    # prod is busy; read a copy
```

`--defer` needs `environments.<name>.defer` in project.yml, and reads the
other environment's warehouse file directly, so that file must not be open
for writing anywhere else. When it is, the run stops with the holder's PID
and `--defer-snapshot` is the way through. See
[Environments: Defer](environments.md#defer).

`--event-time-start` / `--event-time-end` process exactly that range of
windows instead of resuming from recorded state; either may be given alone,
and the end is exclusive. `--force` on a microbatch model reprocesses every
window from its `begin`. See
[Microbatch incremental models](transforms.md#microbatch-incremental-models).

A selector that matched nothing is a warning; a run that selected nothing at
all exits non-zero. The exception is a selection made only of `state:modified`
selectors: when nothing has changed it prints a message and exits 0, so a CI
run with nothing to build passes. Full grammar: [Selecting models](transforms.md#selecting-models).

### havn ls

List the models a selector resolves to, without building anything. A dry run
for the selector grammar `havn transform` takes.

```bash
havn ls [TARGETS...] [--select SEL] [--exclude SEL] [--names] [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `TARGETS` | all | Graph selectors to resolve |
| `--select, -s` | none | Graph selector, repeatable |
| `--exclude, -x` | none | Graph selector whose matches are removed |
| `--names, -n` | false | Print bare model names, one per line, for piping |
| `--env, -e` | none | Environment override |

```bash
havn ls                          # every model, with schema, materialization and tags
havn ls '+gold.orders'           # what a build of gold.orders would touch
havn ls state:modified+ --names  # what `havn transform` would rebuild
```

The warehouse is only opened when a `state:` selector needs it, so `havn ls`
works in a project that has never been built. Exits non-zero when nothing
matched.

### havn jobs

Manage orchestration jobs, the YAML files in `orchestration/` (see [Orchestration Jobs](orchestration-jobs.md)). `NAME` is the job's `name:` or its file name without the extension. A stream defined under `streams:` in `project.yml` is run with `havn stream NAME` instead.

```bash
havn jobs list [--project PATH]                  # jobs with last and next run; the default
havn jobs preview NAME [--project PATH]          # the resolved plan, nothing runs
havn jobs run NAME [--force] [--env NAME] [--project PATH]
havn jobs history [--job NAME] [--limit N] [--project PATH]
havn jobs enable NAME [--project PATH]
havn jobs disable NAME [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--force, -f` | false | On `run`: rebuild every model in the plan, changed or not |
| `--env, -e` | none | On `run`: environment override |
| `--job, -j` | all | On `history`: only this job |
| `--limit, -n` | 20 | On `history`: number of runs |

### havn stream

Run a stream defined under `streams:` in `project.yml`.

```bash
havn stream NAME [--force] [--env NAME] [--project PATH]
```

`--force, -f` rebuilds every model.

### havn lint

Lint SQL files with SQLFluff.

```bash
havn lint [--fix] [--style] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `--fix` | Auto-fix violations |
| `--style` | Also check layout, naming and capitalisation rules. Without it only the correctness rules run (ambiguity, references, unused CTEs and similar) |

A `lint.rules` list in `project.yml`, or `rules` in `.sqlfluff`, replaces the default set. The other settings in `.sqlfluff`, such as `exclude_rules`, apply with and without `--style`. `havn lint` does not lint `havn_packages/`.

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

### havn api

Print what the running server answers on an address, as JSON. Only reading
addresses: the command sends a GET.

```bash
havn api ADDRESS [--project PATH]
havn api /api/lineage/gold.orders
```

The addresses are in the [API reference](api-reference.md).

`havn query`, `havn tables`, `havn history` and `havn api` go to the server when
one is running for the project. With `HAVN_TOKEN` set to a token (see
[Tokens](auth.md#tokens-for-programs)) you see what that user may see.

## Semantic Layer

Metrics are defined as YAML in the project's `metrics/` directory. See [Semantic Layer](semantic-layer.md) for the definition format.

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

Register it with an MCP client, for example:

```bash
claude mcp add havn -- havn mcp -p /path/to/project
```

Tools exposed: `query`, `list_tables`, `describe_table`, `list_models`, `get_model`, `model_lineage`, `bind_model`, `run_history`, `list_metrics`, `query_metric`, `run_unit_tests`, `ask`, `submit_change_set`, `get_change_set`, `run_transform`. See [MCP server](mcp.md).

## Data Quality

### havn check

Validate SQL models, run assertions, contracts, and unit tests.

```bash
havn check [TARGETS...] [--unit-tests/--no-unit-tests] [--env NAME] [--project PATH]
```

Runs model validation, inline assertions, YAML contracts, and the unit tests
in `tests/unit/`. Pass `--no-unit-tests` to skip the last step. `TARGETS` takes
the [selectors](#havn-transform) of `havn transform`. The checks of a model that
is not built yet are skipped, and the command says how many.

### havn test

Run model unit tests: fixture rows in, expected rows out.

```bash
havn test [--model NAME] [--verbose] [--env NAME] [--project PATH]
havn test --example [--model NAME] > tests/unit/NAME.yml
```

`--example` prints a test to start from. With `--model` it has that model's own
tables and columns.

Each test runs its model against the mock rows declared in `tests/unit/*.yml`
on a throwaway in-memory DuckDB, so nothing is read from or written to the
warehouse. `--verbose, -v` prints the rows that differ. Exits 1 if any test fails.
See [Unit Tests](unit-tests.md).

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

### havn profile

Show model profile statistics.

```bash
havn profile [MODEL] [--project PATH]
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
havn contracts [TARGETS...] [--history] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `TARGETS` | Contract names or model names to run |
| `--history` | Show contract history instead of running |

## Model Analysis

### havn lineage

Show column-level lineage for a model.

```bash
havn lineage MODEL [--json] [--project PATH]
```

### havn impact

Analyze downstream impact of changing a model or column: the models made from it, and the dashboards, reports, saved answers, metrics and exports that read them.

```bash
havn impact MODEL [--column NAME] [--json] [--project PATH]
```

### havn rename-column

Rename a column in the model that defines it and everywhere it is read.

```bash
havn rename-column MODEL COLUMN NEW_NAME [--dry-run] [--force] [--yes] [--env NAME] [--project PATH]
```

Prints every site it found, with the clause each one sits in, and every place
it cannot see through. Writes nothing until you confirm, and either writes
every file or none.

```bash
# Look first: the sites and the blockers, nothing written
havn rename-column silver.customers customer_id cust_id --dry-run

# Rename, asking before it writes
havn rename-column silver.customers customer_id cust_id

# Rename the places it can see, leaving the blocked ones alone
havn rename-column silver.customers customer_id cust_id --force
```

A rename refuses while anything is blocked. A downstream `SELECT *`,
`COLUMNS(...)`, `UNION BY NAME`, a relation-position macro call, an
unqualified reference two relations could own, or a metrics or contracts YAML
naming the column each block it; `--force` goes ahead with the rest. See
[Refactoring](refactoring.md).

### havn promote

Promote SQL to a transform model file.

```bash
havn promote SQL_SOURCE [--name NAME] [--schema NAME] [--desc TEXT] [--file PATH] [--overwrite] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `SQL_SOURCE` | none | SQL, or the path of a `.sql` file or a `.dpnb` notebook. Of a notebook, the last SQL cell is used. |
| `--name, -n` | none | Model name |
| `--schema, -s` | `bronze` | Target schema |
| `--desc` | none | Description of the model |
| `--file, -f` | none | Read the SQL from this file instead |
| `--overwrite` | false | Replace a model file that exists |

### havn debug

Generate a debug notebook for a failed model.

```bash
havn debug MODEL [--anyway] [--project PATH]
```

When the last build of the model was good, it says so and makes nothing. `--anyway` makes the notebook all the same.

Creates a `.dpnb` notebook pre-populated with error info, upstream queries, and the failing SQL.

## Diff and Versioning

### havn snapshot

Named snapshots of the project and data state, for `havn diff --snapshot NAME`. They store a fingerprint, not table data; use `havn version` for restorable copies. See [Versioning](versioning.md).

```bash
havn snapshot create [NAME] [--project PATH]    # name is generated if omitted
havn snapshot list [--project PATH]
havn snapshot delete NAME [--project PATH]
```

### havn diff

Run the SQL of the models and compare the result with the tables, without changing anything.

```bash
havn diff [TARGETS...] [--target SCHEMA] [--all] [--format FMT] [--rows] [--full] [--against REF] [--snapshot NAME] [--exit-nonzero-on-change] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `TARGETS` | every model | Models to compare, with the [selectors](#havn-transform) of `havn transform` |
| `--target, -t` | none | Only the models in one schema |
| `--all, -a` | false | List the models that would not change as well |
| `--format, -f` | `table` | Output format: `table` or `json` |
| `--rows` | false | Print sample rows |
| `--full` | false | Print every changed row |
| `--against` | none | Only models whose files differ from a git branch, tag or commit, and the models below them whose rows change |
| `--snapshot` | none | Compare with a snapshot made by `havn snapshot create` |
| `--exit-nonzero-on-change` | false | Exit with code 2 when a model has changed rows or columns, or cannot be compared (for CI) |

```bash
havn diff                    # every model
havn diff gold.orders        # one model, with details
havn diff silver.orders+     # it and everything below it
havn diff --against main     # models you have changed on this branch
```

Only the models that would change are listed, and a model you name. A model below a changed one is compared as it will be once that one is built, and the table names the model it reads. See [Versioning](versioning.md) for how rows are matched.

## Connectors

### havn connect

Set up a data source: test the connection, write the ingest script and add it to `project.yml`.

```bash
havn connect TYPE [OPTIONS] [--project PATH]
havn connect list              # the types there are
```

| Flag | Default | Description |
|------|---------|-------------|
| `--name, -n` | made from the type | Name of the connection |
| `--tables, -t` | all | Tables to fetch, separated by commas |
| `--schema, -s` | `landing` | Schema to put them in |
| `--schedule` | none | Cron expression |
| `--overwrite` | false | Replace the connection that has this name; without it a taken name is refused |
| `--test` | false | Only test the connection |
| `--discover` | false | Only list the tables that can be fetched |
| `--config, -c` | none | Settings as JSON, or a file with JSON |
| `--set KEY=VALUE` | none | One setting; repeat for more |
| `--host`, `--port`, `--database`, `--user`, `--password`, `--url`, `--api-key`, `--token`, `--path` | none | Short forms of common settings |

[Connectors](connectors.md) lists the settings of each type.

### havn connectors

Work with the connections that are set up. The name is the one in `project.yml`.

```bash
havn connectors list                  # connections in this project
havn connectors available             # types there are
havn connectors test NAME             # test the connection
havn connectors sync NAME             # run its ingest script
havn connectors regenerate NAME       # write the script again from the settings; shows what is lost and asks (`--yes`: does not ask)
havn connectors remove NAME           # delete the script and the settings
```

## CDC

### havn cdc

View and manage CDC state.

```bash
havn cdc ACTION [--connector NAME] [--table NAME] [--project PATH]
```

Actions:

- `status`: show the state of each table
- `reset`: forget how far a connector has come, so the next sync starts over. Needs `--connector`; `--table` limits it to one table.

## Scheduling

### havn schedule

Show what starts by itself, when each is next, and whether a scheduler is
running. It starts nothing, except when a service runs it (see
[Scheduler](scheduler.md)). `havn schedule start` runs the scheduler in this
terminal until you stop it. Scheduled runs build the environment's warehouse
(default: the active environment, as `havn stream`). Only one scheduler may
run per warehouse; a second one refuses to start and names the process that
holds it.

```bash
havn schedule [--env ENV] [--project PATH]
havn schedule start [--env ENV] [--project PATH]
havn schedule --history [--name NAME] [--status STATUS] [--limit N] [--env ENV]
```

### havn watch

Watch for file changes and auto-rebuild. A rebuild runs two seconds after the
last save and waits while another run holds the project's run gate.

```bash
havn watch [--route GLOB] [--project PATH]
```

## Masking

### havn mask

Manage masking policies. See [Masking](masking.md).

```bash
havn mask list
havn mask add --schema S --table T --column C --method M [OPTIONS]
havn mask exempt --id POLICY_ID --exempt NAMES
havn mask remove --id POLICY_ID
```

| Flag | Description |
|------|-------------|
| `--schema, -s`, `--table, -t`, `--column, -c` | The column to mask |
| `--method, -m` | `hash`, `redact`, `null`, `partial`, `truncate`, `email`, `phone`, `first_initial`, `ip_address`, `credit_card`, `range`, `noise`, `date_shift` or `consistent_hash` |
| `--show-first`, `--show-last` | With `partial`: how many characters to leave at the start and the end |
| `--condition-column`, `--condition-value` | Only mask rows where this column has this value |
| `--exempt` | For `add` and `exempt`: roles and usernames that see the real values, such as `admin,ida`, or `nobody`. `add` uses `admin` when it is left out |
| `--id` | For `remove` and `exempt`: the id, or the start of it as `havn mask list` prints it. Several with commas |
| `--env, -e` | Environment override |

### havn access

Keep the masks and the row policies in a file. See [Masking](masking.md#in-a-file).

```bash
havn access export [FILE] [--env NAME] [--project PATH]
havn access apply [FILE] [--dry-run] [--remove] [--yes] [--env NAME] [--project PATH]
```

| Argument/Flag | Default | Description |
|---------------|---------|-------------|
| `FILE` | `access.yml` in the project | The file |
| `--dry-run` | off | Say what would change, and change nothing |
| `--remove` | off | Also remove what the warehouse has and the file has not |
| `--yes, -y` | off | Do not ask |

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

## Branches

### havn branch

A warehouse per git branch: build what the branch changed, diff it against the base. Needs `branches: {enabled: true}` in `project.yml`, which a project made by `havn init` has; see [Branches](branches.md).

```bash
havn branch status
havn branch enable
havn branch disable
havn branch build
havn branch diff [MODELS...]
havn branch list
havn branch reset
havn branch clean
```

| Subcommand | Description |
|------------|-------------|
| `status` | Which branch and warehouse are active, what is built locally, what is deferred |
| `enable` | Give each branch a warehouse of its own (`branches.enabled` in `project.yml`) |
| `disable` | Let every branch build into one warehouse; warehouses that exist are kept |
| `build` | Build the models this branch changed (`state:modified+` against the base); everything else is read from the base, read-only |
| `diff [MODELS]...` | Data diff of the branch's models against the base: schema and rows |
| `list` | Branch warehouses on disk, and whether their git branch still exists |
| `reset` | Delete this branch's warehouse so the next build starts from the base again |
| `clean` | Delete warehouses of branches that were merged into main or deleted |

Options shared by `status`, `build`, `diff` and `reset`:

| Flag | Description |
|------|-------------|
| `--name, -n` | Git branch to act for (default: the checked-out one). CI passes the PR branch here |
| `--base PATH` | Warehouse file to use as the base instead of the configured one (a CI artifact, a backup). Not on `reset` |
| `--project, -p` | Project directory (default: current dir) |

Per subcommand:

| Subcommand | Flag | Description |
|------------|------|-------------|
| `status`, `diff`, `list` | `--json` | Machine-readable output |
| `build` | `--force, -f` | Rebuild every planned model, changed since the last branch build or not |
| `build` | `--no-prune` | Keep branch copies of models that match the base again |
| `build` | `--plan` | Show what would be built and pruned, change nothing |
| `build` | `--defer-snapshot` | Read the base through a consistent copy, for when a job holds it open |
| `diff` | `--markdown, --md` | Print the pull-request comment markdown |
| `diff` | `--output, -o` | Write the output to this file instead of stdout |
| `diff` | `--full` | Every changed row, not samples |
| `diff` | `--exit-nonzero-on-change` | Exit 2 when anything differs (for CI) |
| `reset` | `--yes, -y` | Do not ask for confirmation |
| `clean` | `--dry-run` | List what would be deleted |
| `clean` | `--include-unknown` | Also delete files whose branch cannot be named |

### havn ci

```bash
havn ci generate [--project PATH]
havn ci comment [--markdown FILE] [--repo OWNER/REPO] [--pr N]
havn ci diff-comment [--json FILE] [--repo OWNER/REPO] [--pr N]
```

`generate` writes GitHub Actions workflows that put a data diff on every pull request: a base workflow and a PR workflow.

`comment` posts a markdown data diff to a pull request and updates havn's earlier comment instead of adding a new one.

`diff-comment` posts a comment built from a `diff-results.json` file (`--json`, default `diff-results.json`) to a pull request.

| Flag | Default | Description |
|------|---------|-------------|
| `--markdown, -m` | `havn-data-diff.md` | Markdown file to post (from `havn branch diff --markdown`) |
| `--repo` | none | GitHub repo (`owner/repo`) |
| `--pr` | none | Pull request number |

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
| `list` | List the change sets that wait. When none does, those applied or discarded; `--all` shows both |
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

## Secrets and users

### havn secrets

Manage the keys in `.env`. Values are masked when listed.

```bash
havn secrets list [--project PATH]
havn secrets set KEY VALUE [--project PATH]
havn secrets delete KEY [--project PATH]
```

### havn users

Manage platform users for `havn serve --auth`. See [Auth](auth.md).

```bash
havn users list [--json] [--project PATH]
havn users create USERNAME PASSWORD [--role admin|editor|viewer] [--project PATH]
havn users create USERNAME --password-stdin [--attribute KEY=VALUE]... [--no-python] [--project PATH]
havn users delete USERNAME [--project PATH]
```

The password must be at least 8 characters. `--role, -r` defaults to `viewer`.

- `--password-stdin` reads the password from standard input. A password given as an argument ends up in the shell history and is visible to other users of the machine while the command runs.
- `--attribute, -a` sets a user attribute and can be repeated: `-a simple_only=true -a region=nord`. The value is stored as text.
- `havn users list --json` prints one JSON list with `username`, `role`, `display_name`, `created_at`, `last_login` and `attributes` for each user, and `[]` when there are none. A script that creates an account can read it back this way.

## Server

### havn serve

Start the web UI server.

```bash
havn serve [--port PORT] [--host HOST] [--auth] [--watch] [--schedule] [--trusted-proxy ADDRESS]...
           [--pg-port PORT] [--pg-host HOST] [--pg-cert FILE] [--pg-key FILE] [--pg-tls MODE]
           [--pg-proxy-protocol]
           [--env NAME] [--project PATH]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--port` | 3000 | Server port |
| `--host` | 127.0.0.1 | Server host |
| `--auth` | false | Require [sign-in](auth.md). Also `HAVN_AUTH=1` in the environment |
| `--watch, -w` | false | Rebuild models when their files change |
| `--schedule, -s` | false | Run [schedules](scheduler.md) in the server. Also `HAVN_SCHEDULE=1` in the environment |
| `--trusted-proxy` | none | Address or network of a reverse proxy whose `X-Forwarded-For` is believed; repeatable. See [Behind a reverse proxy](auth.md#behind-a-reverse-proxy) |
| `--pg-port` | off | Port of the [PostgreSQL endpoint](bi-tools.md) for Power BI, Tableau and other PostgreSQL clients. Also `HAVN_PG_PORT` |
| `--pg-host` | the `--host` | Address the endpoint listens on. Also `HAVN_PG_HOST` |
| `--pg-cert`, `--pg-key` | none | Certificate and private key (PEM) for encrypted connections. Also `HAVN_PG_CERT`, `HAVN_PG_KEY` |
| `--pg-tls` | `required` | `required`, `proxy` or `off`: who may connect without encryption. See [Encryption](bi-tools.md#encryption). Also `HAVN_PG_TLS` |
| `--pg-proxy-protocol` | off | With `--pg-tls proxy`: the proxy opens every connection with a PROXY protocol header that names the client. Also `HAVN_PG_PROXY_PROTOCOL` |
| `--env, -e` | none | Environment to use |

A server that listens on another address than this machine's own without
`--auth` prints a warning: everyone who can reach it is an admin.

The `--pg-*` options can also be set under `server.postgres` in
[`project.yml`](configuration.md#server).

## Environments and Packages

### havn env

Choose the environment that commands use when they have no `--env`.

```bash
havn env ACTION [NAME]
```

Actions:

- `list`: Show all environments, mark active with star
- `use <name>`: Set active environment (writes `.havn-env`)
- `show`: Show current active environment, plus its defer target and whether
  that target's file can be opened right now
- `reset`: Clear active environment

### havn deploy

Build a git ref in an environment's warehouse, rolling back on failure.

```bash
havn deploy ENV [--ref REF] [--plan] [--project PATH]

havn deploy prod --plan              # what would rebuild; changes nothing
havn deploy prod                     # deploy main to prod
havn deploy staging --ref release-3  # any branch, tag or commit
```

The ref is checked out into a temporary worktree, so the code that runs is that
commit's, not whatever is checked out. It rebuilds every model whose SQL or
upstream differs from what that environment last built (`state:modified+`).
Those models are snapshotted first: table data, view definitions, which ones did
not exist yet, and their build state. If any of them fails to build (an error,
a failed error-level check, a blocked upstream), all of them are put back
exactly as they were, and the command exits 1 naming the models that failed.
Ingest does not run; deploy the models, not the data feeding them.

Also available from the web UI (Ship) and `POST /api/deploys`.

### havn macros

List registered Python SQL macros.

```bash
havn macros [NAME] [--project PATH]
```

Shows all macros discovered from the `macros/` directory, from installed packages, and from havn's built-in library: name, parameters, return type, origin and the first line of the docstring. `havn macros NAME` prints one macro's signature, source file and full docstring.

### havn packages

Install and inspect shared model and macro packages. See [Packages](packages.md).

```bash
havn packages list               # list installed packages: rev, commit, counts
havn packages                    # same as `havn packages list`
havn packages install            # install what project.yml declares
havn packages install --upgrade  # re-resolve each rev instead of using the lock
havn packages remove crm         # delete a checkout and its lock entry
```

Packages are declared under `packages:` in `project.yml` as `{name, git, rev}`
or `{name, path}`, installed into `havn_packages/`, and pinned by
`havn_packages.lock`. A package's models are namespaced into `<pkg>_<schema>`
and selectable with `package:<name>`.

### havn registry

Review the questions the [simple view](simple-view.md) has learned, and offer them to every workspace that shares the registry (`HAVN_REGISTRY_DIR`, default `.havn/registry`).

```bash
havn registry list                    # candidates, approved questions, and requests it could not handle
havn registry show ID                 # the question, its plan and every value to review
havn registry approve ID [--reviewed] # offer it; refused while values wait for review, unless --reviewed
havn registry reject ID               # delete the candidate
```

### havn ai usage

Tokens used by the language model, per day and model, for the simple view and for Ask (`used_by`). A `~` marks a figure estimated from the length of the text, for providers that report no count.

```bash
havn ai usage                    # this month (UTC)
havn ai usage --month 2026-12    # another month
havn ai usage --csv
```

### havn version

Copies of the tables that you can go back to. See [Versioning](versioning.md).

```bash
havn version list                          # list tracked versions (default action)
havn version create --desc "Before migration"
havn version diff --from run-5 --id run-8
havn version restore --id run-5
havn version timeline --table gold.customers
havn version cleanup --keep 5              # keeps 10 if you do not say
```

To print the installed havn package version instead, use `havn --version` (or `havn -V`).

## Interactive

### havn shell

Open an interactive SQL REPL connected to the warehouse. Supports multi-line
queries, history, and tab completion.

```bash
havn shell [--no-history] [--env NAME] [--project PATH]
```

`--no-history` does not save what you type.

### havn explain

Print the query plan of a model.

```bash
havn explain MODEL [--analyze] [--raw] [--json] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `--analyze, -a` | Run the query and show how long each step took |
| `--raw` | Print the text from DuckDB instead of a tree |
| `--json` | Print the tree as JSON |

## Pipeline Rewind

### havn restore

Restore a model's table to the state captured by a past run, then rebuild what depends on it.

```bash
havn restore MODEL --run RUN_ID [--cascade | --no-cascade] [--hold | --no-hold] [--env NAME] [--project PATH]
```

`--run, -r` is required; find run ids with `havn rewind runs`. `--cascade` (the default) re-runs the downstream models. `--hold` (the default) keeps the table as it is until `havn release`; with `--no-hold` the next build writes over it.

### havn release

Let builds write a restored table again. Without a name it lists the tables that are held.

```bash
havn release [MODEL] [--env NAME] [--project PATH]
```

### havn rewind

Look at what Pipeline Rewind has saved. See [Versioning](versioning.md).

```bash
havn rewind runs [--limit N]
havn rewind gold.orders [--limit N]     # the versions of a table that are kept
havn rewind snapshot --run RUN_ID [--limit N]
havn rewind sample --run RUN_ID --model NAME [--limit N]
havn rewind gc
```

| Subcommand | Description |
|------------|-------------|
| `runs` | Recent runs (the default) |
| `snapshot` | What was saved for each model in a run |
| `sample` | Rows of one model as they were |
| `gc` | Delete what is older than the retention setting |

All accept `--env, -e` and `--project, -p`.

## Schema Sentinel

### havn sentinel

Find changes in the columns of the sources, and the models they touch. See [Sentinel](sentinel.md).

```bash
havn sentinel check [--source NAME]
havn sentinel diffs [--limit N]
havn sentinel impacts --diff DIFF_ID
havn sentinel history --source NAME [--limit N]
```

All accept `--env, -e` and `--project, -p`. `check` is the default. It exits with 0 also when something has changed.

## Pull Requests

### havn pr

Pull requests inside the project, without GitHub. They need a git repository. See [Pull Requests](pull-requests.md).

```bash
havn pr [--status open|merged|closed]
havn pr create [--branch NAME] [--title TEXT] [--description TEXT] [--base BRANCH] [--author NAME] [--no-approval]
havn pr show ID
havn pr diff ID [--lines]
havn pr build ID
havn pr review ID [--ai]
havn pr comment ID "TEXT" [--author NAME]
havn pr approve ID [--reviewer NAME]
havn pr request-changes ID [--reviewer NAME] [--reason TEXT]
havn pr merge ID [--user NAME]
havn pr undo ID [--user NAME]
havn pr close ID [--user NAME]
```

| Subcommand | Description |
|------------|-------------|
| (none) | List pull requests |
| `create` | Make one from the current branch, or from `--branch`. `--no-approval` lets it be merged without an approval |
| `show` | Status, result of the last build, comments |
| `diff` | The files that differ |
| `build` | Build the branch in a folder of its own and compare the data |
| `review` | A text to give to an AI assistant. `--ai` prints only that text, for use in a pipe |
| `merge`, `close` | Finish it, with or without the changes |

## Arrow Flight SQL

### havn flight

Start an Arrow Flight server, for clients that use `pyarrow.flight`. It cannot
run at the same time as `havn serve`. See [Flight](flight-sql.md) for what works.

```bash
havn flight [--host HOST] [--port PORT] [--token TOKEN]
```

| Flag | Default | Description |
|------|---------|-------------|
| `--host` | `0.0.0.0` | Address to bind |
| `--port` | `50051` | Port to bind |
| `--token` | `$HAVN_FLIGHT_TOKEN` | Require this token for Bearer or Basic auth. With no token set, authentication is off |

## API polling

### havn poll

Poll a connector's API on an interval and land the rows, tracking progress in `_havn.cdc_state`. See [CDC](cdc.md).

```bash
havn poll start --connector NAME [--interval SECONDS] [--foreground | --background] [--env NAME] [--project PATH]
havn poll once --connector NAME [--env NAME] [--project PATH]
havn poll stop --connector NAME [--project PATH]
havn poll status [--project PATH]
```

| Subcommand | Description |
|------------|-------------|
| `start` | Poll until stopped. `--interval` is in seconds (default 60); `--foreground` is the default, `--background` detaches and records a pidfile |
| `once` | One poll, then exit |
| `stop` | Stop a background poller by its pidfile |
| `status` | Active pollers and their state from `_havn.cdc_state` |

## Migration

### havn migrate

Move the warehouse from DuckDB to DuckLake, or back.

```bash
havn migrate --to ducklake [--catalog PATH] [--data-path DIR] [--project PATH]
havn migrate --to duckdb [--path FILE] [--project PATH]
```

| Flag | Description |
|------|-------------|
| `--to` | `ducklake` or `duckdb` |
| `--catalog`, `--data-path` | With `ducklake`: where the catalog and the data go |
| `--path` | With `duckdb`: the new warehouse file |
