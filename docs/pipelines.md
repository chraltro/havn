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

Only CSV files that changed are loaded again. See [Seeds](seeds.md).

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
havn schedule start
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
import json
from urllib.request import urlopen

import pyarrow as pa

with urlopen("https://api.example.com/customers") as response:
    customers = pa.Table.from_pylist(json.load(response))

db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE OR REPLACE TABLE landing.customers AS SELECT * FROM customers")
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

## Export Scripts

A script in `export/` takes data out of the warehouse: into a file, or to
another system. It gets three names besides `db`:

- `out` is the folder `output/<script name>/` in the project. Write the files
  there. The folder is made when the script uses the name.
- `preview` is `True` when the script runs as a preview and `False` in a real
  run. Send to another system only when it is `False`, and print what would
  have been sent when it is `True`.
- `company` is the name of the company in the books that are connected, or the
  name of the project.
- `havn.files` writes the usual files with the standard library alone:

```python
# export/revenue.py
"""Revenue per customer

One Excel file and one PDF for the board.
"""
from havn.files import write_csv, write_pdf, write_xlsx

rows = db.execute("SELECT customer, revenue FROM gold.revenue ORDER BY 2 DESC").fetchall()
write_xlsx(out / "revenue.xlsx", ["Customer", "Revenue"], rows)
write_pdf(out / "revenue.pdf", "Revenue per customer", ["Customer", "Revenue"], rows)
write_csv(out / "revenue.csv", ["Customer", "Revenue"], rows)   # semicolons, decimal comma
print(f"{len(rows)} customers")
```

`write_xlsx` also takes `{sheet name: (columns, rows)}` for several sheets, and
`above=[f"{company}. Revenue per customer, 2026", "From the invoices"]` for lines
of text over the table. The first of them stands at the foot of every printed
page. The column names are printed on every page.
`write_csv` writes what Excel opens in Norway; `delimiter=","` with
`decimal="."` is the file other programs expect. `write_pdf` writes an A4 page
with the title over one table, numbers to the right, the column names on every
page and page numbers. It turns the page on its side when the table is wide.
It writes the letters of Western European languages, and one table per file.
For anything else (a chart, a letter, another layout) import a library you
have installed, or write HTML or SVG.

The first lines of the docstring are the export's name and description in the
simple view.

### Preview

**Preview** in the editor (or `Ctrl+Shift+Enter` in an export script) shows what the
script would produce, without producing it. It also runs the text in the
editor that is not saved yet. A table file (`.xlsx`, `.csv`, `.tsv`,
`.parquet`) is shown with its first 20 rows and its number of rows. A PDF, a
picture (`.png`, `.jpg`, `.gif`, `.webp`, `.svg`) and a web page (`.html`) are
shown as they look. Text files are shown as text. What the script printed is
in the output panel.

A preview runs in a process of its own, as the user who asked:

- Every file it writes inside the project lands in a scratch folder that is
  deleted afterwards. It cannot remove or rename a file in the project.
- What it does to the warehouse is rolled back. `ATTACH` is refused, and
  `COPY ... TO` writes into the scratch folder.
- It has no network. A script that sends something sees `preview` and prints
  what it would send.
- It runs without the server's own secrets. The secrets in the project's
  `.env` are there, and masked in what it prints.
- It is stopped after 120 seconds.

Two things a preview cannot do. A library that writes files without Python's
`open` (pyarrow and polars do) writes where the script says, so use `out`,
which points into the scratch folder during a preview. A script that has to
read from the network before it can write anything stops in the preview.

A PDF, picture or web page from a preview is kept for a day under
`.havn/export-previews/`, for the user who made the preview and nobody else.
A PDF is shown as pictures of its first three pages when `pdftoppm`
(poppler-utils) is installed, which the Docker image has. Without it the
browser's own PDF viewer is used, and most phones have none. A web page is
shown in a frame where no script runs.

`POST /api/exports/preview` with `{"script_path": "export/revenue.py"}` (and
`"source"` for text that is not saved) returns the same: `ok`, `error`,
`output`, `notes` and `files`.

### A process of its own

`# @havn: isolate=true` in the first lines makes every run of the script
happen in a separate process that does not have the server's own secrets, such
as the token of the language model. An export made in the simple view has the
line. Without it a script runs inside the server, as before, unless masking or
a row policy applies to the user: then it runs in such a process too, see
[Governed Python](governance.md#governed-python).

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

Shows all pipeline runs with type, target, status, duration, and row counts. The **Runs** tab (under **Observe**) shows the same log in the web UI, with the error of each failed run, the job it was, who or what started it and when it was planned. On top is what runs now, with **Stop**.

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

- [Orchestration Jobs](orchestration-jobs.md): targets, schedules and the job editor
- [Transforms](transforms.md): SQL model details
- [Configuration](configuration.md): full `project.yml` reference
- [Scheduler](scheduler.md): cron scheduling details
- [Connectors](connectors.md): automated data ingestion
- [Sentinel](sentinel.md): schema changes in the sources
- [CLI Reference](cli-reference.md): all pipeline-related commands
