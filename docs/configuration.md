# Configuration

The settings of a project are in `project.yml` in the project folder. Passwords and keys are in `.env` next to it. This page lists every section of `project.yml`, with the details or a link to the page that has them.

Only the name is needed to begin with:

```yaml
name: my-project
```

Three things that older versions had in `project.yml` have files of their own: jobs are in `orchestration/*.yml` ([Orchestration Jobs](orchestration-jobs.md)), sources in `sources.yml` ([Sources](sources.md#declaring-sources)) and exposures in `exposures.yml` ([Sources](sources.md#exposures)). A setting that havn does not know is ignored without a message, so check the spelling when something has no effect.

## All Sections

| Section | What it sets | Described in |
|---------|--------------|--------------|
| `name`, `description` | Shown in the web UI and in the logs | |
| `currency` | Three letters, such as `NOK`, for numbers shown as currency. Without it, that of the accounts the project loads | |
| `database` | The warehouse file and its limits | [below](#database) |
| `connections` | Other databases and services | [below](#connections) |
| `environments` | Dev, staging and prod | [below](#environments) |
| `branches` | A warehouse for each git branch | [Branches](branches.md) |
| `streams` | Pipelines in the older form | [below](#streams) |
| `scheduler` | How schedules run | [below](#scheduler) |
| `server` | Which reverse proxies are trusted | [below](#server) |
| `packages` | Shared models and macros | [below](#packages) |
| `models` | The key of a model, for `havn diff` | [below](#models) |
| `snapshots` | Column names in snapshot models | [Transforms](transforms.md#snapshot-models-scd2) |
| `lint` | SQL checks | [below](#lint) |
| `validation` | `schema_drift: warn` tells when the columns of a model have changed | [Contracts](contracts.md) |
| `policies` | Columns that may not be used in some schemas | [below](#policies) |
| `alerts` | Messages to Slack, a webhook or by e-mail | [below](#alerts) |
| `sentinel` | What happens when a source changes shape | [Sentinel](sentinel.md#configuration) |
| `rewind` | How long earlier data is kept | [Versioning](versioning.md#settings) |
| `governance` | Python for users with limited access | [Governance](governance.md#governed-python) |
| `performance` | What is recorded about builds | [Performance](performance.md) |
| `resources` | How many tasks run at once | [Resources](resources.md) |
| `streaming` | How often events are moved to `landing` | [Streaming](streaming.md#settings) |
| `live` | Models that refresh by themselves | [Live Models](live-models.md#settings) |
| `ai` | The language model behind Ask and the simple view | [Ask](ask.md#configuration) |
| `simple_view` | The front end for people who do not write SQL | [Simple View](simple-view.md) |
| `sharing` | Published dashboards | [Dashboards and Sharing](dashboards-sharing.md) |
| `reports` | Mail and Slack for scheduled reports | [Dashboards and Sharing](dashboards-sharing.md#configuration) |
| `telemetry` | Prometheus, OpenTelemetry, OpenLineage | [Telemetry](telemetry.md) |

## Database

```yaml
database:
  path: warehouse.duckdb
  memory_limit: 75%        # or 4GB
  threads: 4
```

| Option | Default | Meaning |
|--------|---------|---------|
| `path` | `warehouse.duckdb` | The file, from the project folder |
| `memory_limit` | DuckDB decides | How much memory DuckDB may use in all. Beyond that it writes to disk. |
| `threads` | DuckDB decides | How many threads DuckDB uses |
| `backend` | `duckdb` | `ducklake` stores the tables as Parquet files with a catalog. It also needs `catalog` (a `.ducklake` file or a Postgres address) and `data_path` (a folder or `s3://`), and accepts `metadata_schema` and `encrypted`. Start such a project with `havn init --backend ducklake`, or move one with `havn migrate --to ducklake`. |

The limits can also be changed under **Settings > Settings**, in the section **Resources**, and with `GET` and `PUT /api/config/database`.

## Connections

```yaml
connections:
  prod_postgres:
    type: postgres
    host: ${DB_HOST}
    port: 5432
    database: ${DB_NAME}
    user: ${DB_USER}
    password: ${DB_PASSWORD}
```

`havn connect` and the page **Data Sources** write these for you. The settings differ from type to type; see [Connectors](connectors.md).

## Environments

```yaml
environments:
  dev:
    database:
      path: dev_warehouse.duckdb
    defer: prod            # read models dev has not built from prod
  prod:
    database:
      path: prod_warehouse.duckdb
    connections:
      prod_postgres:
        host: db.internal
```

An environment can override `database` and `connections`. Every other section is the same for all of them. Choose one with `--env prod` on a command, or with `havn env use prod` for all commands. See [Environments](environments.md).

## Streams

```yaml
streams:
  full-refresh:
    description: "Everything"
    schedule: "0 6 * * *"
    retries: 2
    steps:
      - seed: [all]
      - ingest: [all]
      - transform: [all]
      - export: [all]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `description` | empty | |
| `steps` | none | `seed`, `ingest`, `transform` and `export`, each with a list of targets or `[all]`. `transform` takes [selectors](transforms.md#selecting-models). |
| `schedule` | none | Cron expression |
| `retries` | `0` | How many times a script or model that fails is tried again. A failed assertion is not tried again. |
| `retry_delay` | `5` | Seconds between the attempts |
| `webhook_url` | none | Address that gets a message when the stream ends |
| `overlap`, `catchup`, `timezone` | as in `scheduler` | See [Scheduler](#scheduler) |

[Pipelines](pipelines.md) describes how a stream runs. For new pipelines, write [jobs](orchestration-jobs.md) instead: [Streams to Jobs](streams-to-jobs.md).

## Scheduler

Settings for `havn schedule start` and `havn serve --schedule`:

```yaml
scheduler:
  max_concurrent: 1
  overlap: skip              # skip | queue
  catchup: false
  timezone: Europe/Oslo
  history_days: 30
```

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `max_concurrent` | int | `1` | How many scheduled runs may execute at the same time; a change takes effect without a restart. Raise it only for streams and jobs that write different tables; see [Scheduler](scheduler.md#concurrency). |
| `overlap` | string | `skip` | When a stream or job is still running (or already waiting) at its next fire: `skip` records the fire as skipped, `queue` lets one run wait. |
| `catchup` | bool | `false` | On start, fires that passed while the scheduler was down are always recorded as `missed`; with `true` the newest one also runs, once. |
| `timezone` | string | server local time | Zone that cron expressions are evaluated in. An unknown name is an error (`havn validate` and scheduler start fail); it never falls back to local time. |
| `history_days` | int | `30` | Retention of the schedule history table. |

`overlap`, `catchup` and `timezone` are defaults: a stream (above) or a job
file in `orchestration/` can set its own. `timezone: local` on a stream or
job means the server's local time even when the project default is a zone.

## Backup

`havn serve` takes a backup of a DuckDB warehouse every night. See [Versioning](versioning.md#every-night).

| Key | Default | Meaning |
|---|---|---|
| `backup.nightly` | `true` | Whether to take one |
| `backup.at` | `"03:30"` | When, in `scheduler.timezone` or else the server's time |
| `backup.keep` | `7` | Nightly backups to keep. Those you took yourself are not counted |

## Server

```yaml
server:
  trusted_proxies: [172.18.0.0/16]   # whose X-Forwarded-For is believed
  postgres:                          # the endpoint for Power BI, Tableau and other PostgreSQL clients
    port: 5432                       # off when not given
    host: 0.0.0.0                    # default: the web server's host
    cert: certs/fullchain.pem        # relative to the project folder
    key: certs/privkey.pem
    tls: required                    # required, proxy or off
    proxy_protocol: false            # with proxy: the proxy sends a PROXY protocol header
    public_host: data.example.com    # the address people connect to, when it differs
    public_port: 5432
```

See [Behind a reverse proxy](auth.md#behind-a-reverse-proxy). `havn serve --trusted-proxy` replaces the list.

`postgres` is described in [Power BI, Tableau and Excel](bi-tools.md). The `--pg-*` options of `havn serve` and the `HAVN_PG_*` environment variables come before these values.

## Packages

```yaml
packages:
  - name: crm
    git: https://github.com/example/havn-crm.git
    rev: v1.4.0          # tag, commit or branch; required for git
  - name: shared
    path: ../shared-models
```

The name becomes the start of the schema names, so it must be a valid SQL name. See [Packages](packages.md).

## Models

`havn diff` needs a key to tell a changed row from a new one. It uses `@grain`, `unique_key` or `@assert unique(...)` in the model. To use another one, write it in the SQL file with `-- havn:primary_key = customer_id`, or here:

```yaml
models:
  gold.customers:
    primary_key: customer_id      # or a list
```

Everything else about a model is in its own file.

## Unit tests

```yaml
quality:
  unit_tests_before_build: true
```

The unit tests of a model run before it is built, and a model with a failing one is
not built. Set it to `false` to run them only with `havn test`. **Run** in the
interface has a choice for the single run.

## Lint

```yaml
lint:
  dialect: duckdb
  rules: [AM04, RF01]
```

Without `rules`, `havn lint` looks for mistakes only: ambiguous joins, references to nothing, common table expressions that are never used. `havn lint --style` adds layout, names and upper and lower case.

If the project has a file `.sqlfluff`, that file decides instead, apart from `rules`. `havn init` writes one. You can edit it under **Settings > Settings**, in the section **SQLFluff Config**.

The editor marks what `havn lint` marks. The light bulb on a mark fixes that rule in the file, or all of them. "Format" and `havn lint --fix` also set layout and upper and lower case.

## Policies

Keeps a column out of some schemas:

```yaml
policies:
  deny:
    - column: national_id
      forbid_in_schemas: [gold]
      reason: only allowed in silver
```

A model in `gold` that names a column `national_id` is not built, and `havn check` reports it. To mean the column of one table only, write `silver.customers.national_id`, or `customers.national_id` for a table of that name in any schema.

The rule reads the SQL of each model. A `SELECT *` is not caught, and neither is a column that an earlier model has given another name, or a Python model, so use [masking](masking.md) to protect the values themselves. When a model reads two tables, write `c.national_id` and not only `national_id`: without the table name havn assumes that the column is the forbidden one.

`havn validate` warns about an entry that matches no column, no table or no schema.

## Alerts

```yaml
alerts:
  channels: [slack, email]        # slack, webhook, email, log
  slack_webhook_url: ${SLACK_WEBHOOK_URL}
  webhook_url: https://alerts.example.com/havn
  email_to: [data@example.com]
  not_started_minutes: 15
  heartbeat_url: ${ALERT_HEARTBEAT_URL}
  on_success: true
  on_failure: true
  freshness_hours: 24
```

| Option | Default | Meaning |
|--------|---------|---------|
| `channels` | every address that is set | Where to send |
| `slack_webhook_url`, `webhook_url` | none | The addresses |
| `email_to` | none | Who gets it by e-mail, through the mail server under [`reports.smtp`](dashboards-sharing.md#configuration) |
| `not_started_minutes` | `15` | Tell when a scheduled run has not started this long after its time. `0` for never. See [Scheduler](scheduler.md#runs-that-did-not-start) |
| `heartbeat_url` | none | An address that is called at a fixed interval, for a [watcher outside of the server](scheduler.md#a-watcher-outside-of-the-server) |
| `heartbeat_minutes` | `5` | How often it is called |
| `heartbeat_internal` | `false` | Allow an address in a private network |
| `on_success` | `true` | Send when a run succeeds |
| `on_failure` | `true` | Send when a stream, a job or a scheduled report fails |
| `on_assertion_failure` | `true` | Send when a check stops a model |
| `freshness_hours` | `24` | After how long a model counts as stale |

An administrator can set the addresses, the mail server and what is sent in **Settings > Alerts**, which also says when nobody is told. An address saved there is kept in `.env` and is not shown again. A job can name its own channels with [`notify`](orchestration-jobs.md).

[Quality](quality.md#alerts) lists what gives an alert.

## Secrets (.env)

Any value in `project.yml`, `sources.yml` or `exposures.yml` can take its value from the environment with `${NAME}`. havn reads the file `.env` in the project folder first:

```
DB_HOST=db.internal
DB_PASSWORD=a-long-password
```

A value in `.env` wins over one that is already in the environment, and a name that is not found stays as `${NAME}`. The file is listed in `.gitignore` and must never be committed.

```bash
havn secrets list                   # names, with the values masked
havn secrets set DB_PASSWORD value
havn secrets delete DB_PASSWORD
```

In the web UI, use the section **Secrets (.env)** under **Settings > Settings**. That and the API need an administrator when sign-in is on. The file is plain text: protect it with the permissions of the operating system.

## Environment Variables

havn also reads a few variables from the environment itself:

| Variable | Meaning |
|----------|---------|
| `HAVN_TOKEN` | [Token](auth.md#tokens-for-programs) for commands that go through a server somebody else started |
| `HAVN_AUTH`, `HAVN_SCHEDULE` | `1` does the same as `havn serve --auth` and `--schedule` |
| `HAVN_SETUP_CODE`, `HAVN_SETUP` | Protect the creation of the first account; see [Servers others can reach](auth.md#servers-others-can-reach) |
| `HAVN_PAGE_CACHE` | `0` turns off the pages the simple view keeps; see [How fast the numbers come](simple-view.md#how-fast-the-numbers-come) |
| `HAVN_LOG_FORMAT` | `json` for one JSON object per log line; see [Observability](observability.md#logs) |
| `HAVN_BRANCH` | Name of the git branch, where git cannot tell; see [Branches](branches.md) |
| `HAVN_METRICS_TOKEN` | Turns `/metrics` on with this token; see [Telemetry](telemetry.md) |
| `HAVN_FLIGHT_TOKEN` | Token for [Flight](flight-sql.md) |
| `HAVN_MCP_ROLE` | Role that an agent has through [MCP](mcp.md) |
| `HAVN_WEBHOOK_SECRET`, `HAVN_WEBHOOK_OPEN` | Protection of the older [webhook](streaming.md) address |
| `HAVN_REGISTRY_DIR` | Where the [simple view](simple-view.md) keeps questions it has learned |
| `HAVN_PROGRESS` | `1` or `0` turns the progress bar of DuckDB on or off |

## When havn edits project.yml

Some actions change `project.yml` (or a job file in `orchestration/`) for you:
adding or removing a connector (`havn connect`, the web UI), saving anomaly
detection or database settings, changing resource allocations, editing a job
or enabling/disabling it, and `havn migrate`. These edits change only the keys
involved and leave the rest of the file as you wrote it: comments, commented-out
examples, key order, blank lines, quoting and `${VAR}` references stay. The file
is written to a temporary file next to it and then moved into place, so an
interrupted write never leaves a truncated `project.yml`.

A few things are normalised when a file is rewritten: block indentation follows
one style for the whole file (taken from the file), YAML 1.1 boolean spellings
such as `yes` or `On` are written as `true`/`false`, and `null` or `~` as an
empty value. The meaning of every value is unchanged. A comment on the same line
as a key that is removed goes with it; comment lines below it are kept. A `<<`
merge in a mapping that havn changes is written out as the keys it supplied, and
a mapping with an anchor is replaced rather than edited, so its aliases keep
their values.

Before the file is replaced, havn reads the new text back and checks that it says
exactly what was intended. If it does not, the file is written without its
comments instead (still valid, same data) and a warning is logged.

A file that is not valid YAML, repeats a key, or contains a value havn cannot
rewrite faithfully is left untouched and the edit fails with a message naming
the file (HTTP 400 in the web UI, exit code 1 on the command line).

## Related Pages

- [Getting Started](getting-started.md): the files of a new project
- [Environments](environments.md): one project, several warehouses
- [Connectors](connectors.md): settings of each type of connection
