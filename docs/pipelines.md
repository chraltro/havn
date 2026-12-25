# Pipelines

A pipeline in havn is either a **stream** or a **job**. A stream is an ordered list of steps (ingest, seed, transform, export) under `streams:` in `project.yml`, run with `havn stream NAME`. A job is a YAML file in `orchestration/` that names targets and lets havn work out the order, run with `havn jobs run NAME`; `havn init` scaffolds jobs. See [Orchestration Jobs](#orchestration-jobs) below.

## Defining Streams

Streams are configured in `project.yml` under the `streams:` key:

```yaml
streams:
  full-refresh:
    description: "Full pipeline rebuild"
    steps:
      - seed: [all]
      - ingest: [all]
      - transform: [all]
      - export: [all]

  daily-etl:
    description: "Daily incremental ETL"
    schedule: "0 6 * * *"
    steps:
      - ingest: [all]
      - transform: [all]

  export-only:
    description: "Re-export without rebuilding"
    steps:
      - export: [all]
```

## Stream Steps

Each step specifies an **action** and a list of **targets**:

### Ingest

Runs Python scripts (`.py`) and notebooks (`.dpnb`) from the `ingest/` directory:

```yaml
- ingest: [all]                    # Run all ingest scripts
- ingest: [customers, orders]     # Run specific scripts
```

Scripts prefixed with `_` (e.g., `_helpers.py`) are skipped. The `db` DuckDB connection is pre-injected into each script.

### Seed

Loads CSV files from the `seeds/` directory into DuckDB tables:

```yaml
- seed: [all]                     # Load all seeds
```

Seeds use change detection -- only modified CSVs are reloaded. See [Seeds](seeds.md).

### Transform

Builds SQL models from the `transform/` directory in dependency order:

```yaml
- transform: [all]               # Build all models
- transform: [gold.summary]      # Build specific models
```

Uses SHA256 change detection to skip unchanged models. See [Transforms](transforms.md).

### Export

Runs Python scripts from the `export/` directory:

```yaml
- export: [all]                   # Run all export scripts
- export: [daily_report]         # Run specific scripts
```

## Running Streams

### Basic Execution

```bash
havn stream full-refresh
```

Executes each step in order. If any ingest step fails, the pipeline stops immediately to preserve data integrity. Projects created by `havn init` define their pipelines as jobs instead; see [Orchestration Jobs](#orchestration-jobs).

### Force Rebuild

```bash
havn stream full-refresh --force
```

Forces all transform models to rebuild regardless of change detection.

### With Environment

```bash
havn stream daily-etl --env prod
```

Uses the production database and environment settings.

## Error Handling

What happens when something fails:

- **A failed ingest script stops the pipeline.** Later steps (transform, export) are skipped, so models are not built on incomplete data.
- **A failed model blocks only what depends on it.** Independent models in the same transform step still build, and models downstream of the failure are skipped. The step then counts as failed: a model error or a rejected error-severity `@assert` stops the stream, and later steps such as export are reported as skipped.
- **A failed export** does not change data upstream of it.

### Retry Support

Streams support automatic retries for transient failures:

```yaml
streams:
  daily-etl:
    description: "Daily ETL with retries"
    retries: 3
    retry_delay: 10
    steps:
      - ingest: [all]
      - transform: [all]
```

- `retries` -- Number of retry attempts per failed step (default: 0)
- `retry_delay` -- Seconds to wait between retries (default: 5)

### Webhook Notifications

Get notified when a stream completes or fails:

```yaml
streams:
  daily-etl:
    webhook_url: "https://hooks.slack.com/services/T.../B.../..."
    steps:
      - ingest: [all]
      - transform: [all]
```

The webhook receives a JSON POST with:

```json
{
  "stream": "daily-etl",
  "status": "success",
  "duration_seconds": 12.3,
  "timestamp": "2025-01-15T06:00:00"
}
```

## Scheduling

Streams can be scheduled with cron expressions:

```yaml
streams:
  daily-etl:
    schedule: "0 6 * * *"    # 6 AM daily
    steps:
      - ingest: [all]
      - transform: [all]
```

Start the scheduler:

```bash
havn schedule
```

See [Scheduler](scheduler.md) for the full cron reference.

## Orchestration Jobs

A job is a YAML file in `orchestration/` that names what to run and, optionally,
when. Unlike a stream, which is an explicit list of steps, a job names *targets*
and lets havn work out the order and the upstream it needs:

```yaml
# orchestration/full-refresh.yml
name: full-refresh
targets:
  - gold.*
  - export/earthquake_report.py
resolve: upstream
retry: 1
schedules:
  - "0 6 * * *"
```

```bash
havn jobs                    # list jobs with last and next run
havn jobs preview full-refresh   # show the resolved plan, without running it
havn jobs run full-refresh
```

### Targets

`targets:` takes the full selector grammar documented under
[Selecting models](transforms.md#selecting-models) -- wildcards, `+x` / `x+` /
`@x`, `n+` depth bounds, and the `tag:`, `path:`, `config.<key>:` and
`state:modified` methods -- plus two things only jobs have:

| Target | Runs |
|---|---|
| `ingest/orders.py` | that ingest script |
| `ingest/orders.py+` | that script, then every model downstream of the tables it creates |
| `export/report.py` | that export script |
| `+export/report.py` | the models the script references, their upstream, then the script |

Script targets are scheduled around the model selection: ingest first, then
models in dependency order, then exports.

### Exclude

`exclude:` takes the same grammar and is subtracted from the selection:

```yaml
name: nightly
targets:
  - tag:daily
exclude:
  - tag:expensive
  - gold.experimental_*
```

### resolve

`resolve:` is a compatibility knob for jobs written before selectors existed.

| Value | Meaning |
|---|---|
| `upstream` (default) | A target with no `+` markers means `+target`: its upstream is pulled in. A downstream expansion also pulls in the upstream of everything it reached, so the plan is always buildable from scratch. |
| `none` | Targets run literally. `gold.orders` is `gold.orders` and nothing else. |

New jobs should set `resolve: none` and say what they mean with the selector
syntax instead. `havn jobs preview <name>` prints the resolved plan, which is
the quickest way to see which mode a job is in.

### full_refresh

By default a job rebuilds every model in its plan, changed or not, so models
that read sources change detection cannot see (`read_csv`, external tables)
stay fresh. Assertions run either way, and a failed one blocks everything
downstream.

```yaml
name: incremental
targets:
  - gold.*
full_refresh: false   # skip models whose SQL and upstream are unchanged
```

With `full_refresh: false` the job builds the way `havn transform` does.
`havn jobs run <name> --force` rebuilds everything regardless.

## Python Ingest Scripts

Ingest scripts are plain Python files. A DuckDB connection is pre-injected as `db`:

```python
# ingest/customers.py
import requests

response = requests.get("https://api.example.com/customers")
data = response.json()

db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE OR REPLACE TABLE landing.customers AS SELECT * FROM ?", [data])
```

### Legacy Format

The older `def run(db)` function format is still supported for backward compatibility:

```python
def run(db):
    db.execute("CREATE SCHEMA IF NOT EXISTS landing")
    db.execute("CREATE OR REPLACE TABLE landing.data AS SELECT 1")
```

### Script Execution

- Scripts run as top-level code with `db` available in the namespace
- `stdout` and `stderr` are captured and logged
- Scripts prefixed with `_` are skipped
- Script output is masked to prevent leaking secrets from `.env`
- A script is stopped after 2 hours, or after 30 minutes with no output and no
  CPU use (stuck on a lock or a dead connection). A script that legitimately
  waits longer on a slow remote source can say so in its first lines:
  `# @havn: idle_timeout=3600` (seconds; `0` turns the idle check off). A
  notebook puts the same line at the top of its first code cell. In a
  job, a script also never runs past what is left of `timeout_minutes`.
- A notebook used as a pipeline step stops at the first cell that fails.

## Running Individual Steps

You can run steps independently without a stream:

```bash
havn run ingest/customers.py       # Run a single script
havn seed                          # Load all seeds
havn transform                     # Build all models
havn run export/daily_report.py    # Run a single export
```

## Pipeline Monitoring

### Run History

```bash
havn history
```

Shows all pipeline runs with type, target, status, duration, and row counts.

### Freshness

```bash
havn freshness --hours 24
```

Checks which models were last built more than 24 hours ago.

### Project Status

```bash
havn status
```

Shows project health: git info, warehouse stats, and last run status.

## Related Pages

- [Transforms](transforms.md) -- SQL model details
- [Configuration](configuration.md) -- Full `project.yml` reference
- [Scheduler](scheduler.md) -- Cron scheduling details
- [Connectors](connectors.md) -- Automated data ingestion
- [CLI Reference](cli-reference.md) -- All pipeline-related commands
