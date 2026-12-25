# Pipelines

A pipeline in havn is either a **job** or a **stream**. A job is a YAML file in `orchestration/` that names targets and lets havn work out the order, run with `havn jobs run NAME`. `havn init` creates two of them, and they are the better choice for a new pipeline. A stream is an ordered list of steps (ingest, seed, transform, export) under `streams:` in `project.yml`, run with `havn stream NAME`.

This page covers streams, ingest and export scripts, and what happens when a step fails. Jobs have [their own page](orchestration-jobs.md).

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

- `retries`: attempts after the first, for each script or model that fails (default: 0)
- `retry_delay`: seconds to wait between attempts (default: 5)

### Webhook Notifications

Get notified when a stream completes or fails:

```yaml
streams:
  daily-etl:
    webhook_url: "https://example.com/hooks/havn"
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

`status` is `success` or `error`. Slack does not accept this format. For Slack messages, and for alerts from every stream and job in the project, use `alerts:` in `project.yml`; see [Quality](quality.md#alerts).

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

A job is a YAML file in `orchestration/` that names what to run and, optionally, when. Where a stream lists its steps, a job names targets, and havn works out the order and the upstream they need:

```yaml
# orchestration/full-refresh.yml
name: full-refresh
targets:
  - gold.*
  - export/earthquake_report.py
retry: 1
schedules:
  - "0 6 * * *"
```

```bash
havn jobs                        # list jobs with last and next run
havn jobs preview full-refresh   # show the resolved plan, without running it
havn jobs run full-refresh
```

[Orchestration Jobs](orchestration-jobs.md) has every field, the target grammar, schedules and the job editor in the web UI. To convert a stream, see [From Streams to Jobs](streams-to-jobs.md).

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
havn run ingest/earthquakes.dpnb   # Run a notebook
havn ingest                        # Run every ingest script
havn seed                          # Load all seeds
havn transform                     # Build all models
havn run export/daily_report.py    # Run a single export
havn export                        # Run every export script
```

## Running From the Web UI

The **Run** button in the top bar runs ingest, transform and export in order. Its menu chooses the steps. **Skip unchanged & schedule=once** is on by default: models whose inputs have not changed are skipped, and so are ingest scripts marked `# @havn: schedule=once` that have already succeeded. Turn it off for a full refresh.

While a run is going, the output panel shows each step as it starts, finishes, is skipped or fails, and the **Run** button becomes **Cancel**. To run one stream, open the command palette with **Ctrl+K** (**Cmd+K** on a Mac) and type its name, or use the scheduler section of **Settings**.

## Snapshots of Each Run

Rewind is on by default: every `havn transform`, every stream and every run started with the **Run** button keeps a snapshot of the models it built, so you can compare runs and restore a model to an earlier one. Jobs do not take these snapshots. See [Versioning](versioning.md).

## Pipeline Monitoring

### Run History

```bash
havn history
```

Shows all pipeline runs with type, target, status, duration, and row counts. The **Runs** tab (under **Observe**) shows the same log in the web UI, with the error of each failed run.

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

- [Orchestration Jobs](orchestration-jobs.md) -- Targets, schedules and the job editor
- [Transforms](transforms.md) -- SQL model details
- [Configuration](configuration.md) -- Full `project.yml` reference
- [Scheduler](scheduler.md) -- Cron scheduling details
- [Connectors](connectors.md) -- Automated data ingestion
- [Sentinel](sentinel.md) -- Schema changes in the sources
- [CLI Reference](cli-reference.md) -- All pipeline-related commands
