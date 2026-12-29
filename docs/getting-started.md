# Getting Started

This guide walks you through installing havn, creating your first project, running a pipeline, and exploring data in the web UI.

## Prerequisites

- Python 3.10 or later, with pip
- Node.js 20 or later, only if you install from source

## Installation

### Install from PyPI

```bash
pip install havn
```

The web UI is part of the package. There is no build step.

### Install from Source (development)

```bash
git clone https://github.com/chraltro/havn
cd havn
pip install -e ".[dev]"
cd frontend && npm install && npm run build
```

`[dev]` adds what the test suite needs. While you work on the frontend, `npm run dev` serves it on port 5173 and passes API requests on to `havn serve` on port 3000.

### Docker

```bash
docker run -v "$(pwd)":/project -p 3000:3000 ghcr.io/chraltro/havn \
  serve --host 0.0.0.0 --auth
```

Open http://localhost:3000 and create the first account. If others can reach
the port, set `HAVN_SETUP_CODE` first, so that nobody creates it before you: see
[Servers others can reach](auth.md#servers-others-can-reach).

The image runs `havn serve --host 0.0.0.0` when you give no command. That has
no sign-in: everyone who can reach the port is an admin and can run scripts.
Two environment variables turn sign-in and the scheduler on without a command:

```bash
docker run -e HAVN_AUTH=1 -e HAVN_SCHEDULE=1 \
  -v "$(pwd)":/project -p 3000:3000 ghcr.io/chraltro/havn
```

## Create a New Project

Scaffold a new project with `havn init`:

```bash
havn init my-project
cd my-project
```

This creates the following structure:

```
my-project/
  ingest/               # Python scripts and .dpnb notebooks for data ingestion
    earthquakes.dpnb    # Sample ingest notebook (USGS earthquake data)
  transform/
    bronze/             # Light cleanup SQL
      earthquakes.sql
    silver/             # Business logic SQL
      earthquake_events.sql
      earthquake_daily.sql
    gold/               # Consumption-ready SQL
      earthquake_summary.sql
      top_earthquakes.sql
      region_risk.sql
      magnitude_frequency.py   # Python model
  export/               # Python scripts for exporting data
    earthquake_report.py
  seeds/                # CSV reference data
    magnitude_scale.csv
  contracts/            # YAML data quality contracts
    quality.yml
  orchestration/        # Jobs: full-refresh.yml, incremental.yml
  macros/               # Python SQL macros
    geo.py
  tests/
    unit/               # Model unit tests (fixtures in, expected rows out)
      top_earthquakes.yml
  notebooks/            # Interactive .dpnb notebooks
    explore.dpnb
  project.yml           # Project configuration
  .env                  # Secrets (never commit this)
  .gitignore
  .sqlfluff             # Lint settings
  CLAUDE.md             # Instructions for AI agents
  .cursorrules          # The same, for Cursor
  .github/copilot-instructions.md   # The same, for Copilot
  .havn/                # Local state (not committed, except pull requests in prs/)
  warehouse.duckdb      # Created after first pipeline run
```

## Run Your First Pipeline

The scaffolded project includes a complete earthquake data pipeline. Run it:

```bash
havn seed
havn jobs run full-refresh
```

`havn seed` loads `seeds/magnitude_scale.csv` as a reference table. The job is defined in `orchestration/full-refresh.yml` and runs:

1. **Ingest**: fetches earthquake data from the USGS API (falls back to sample data offline)
2. **Transform**: builds the gold models and everything upstream of them, in dependency order: `bronze` -> `silver` -> `gold`
3. **Export**: generates a summary report

`orchestration/incremental.yml` is a second job that rebuilds only the models that changed.

## Explore Your Data

### List Tables

```bash
havn tables
```

This shows all tables and views in the warehouse, organized by schema.

### Run Queries

```bash
havn query "SELECT * FROM gold.earthquake_summary LIMIT 10"
```

Output options:

```bash
havn query "SELECT * FROM gold.top_earthquakes" --csv
havn query "SELECT * FROM gold.top_earthquakes" --json
havn query "SELECT COUNT(*) FROM landing.earthquakes" --limit 5
```

### Check Data Quality

```bash
havn contracts
```

This runs all YAML contracts from the `contracts/` directory and reports pass/fail results.

### View Run History

```bash
havn history
```

Shows recent pipeline runs with status, duration, and row counts.

## Start the Web UI

```bash
havn serve
```

This starts the web server on `http://localhost:3000`.

### With Authentication

```bash
havn serve --auth
```

On first launch with `--auth`, the web UI asks you to create an admin user. See [Auth](auth.md) for details.

## A Tour of the Web UI

Five sections sit in the rail down the left edge (a bottom bar on a phone), with Agent and Settings below them. `Alt+1` to `Alt+6` jump between them. The search box in the top bar (`Ctrl+K`, or `Cmd+K` on a Mac) finds any model, table, file or command. The pill beside it shows the active [environment](environments.md) and turns red for production.

### Home

Home shows whether your data is OK, and where to click if it is not:

- **Health tiles**: models up to date, changed or not built, checks passing, the last pipeline run, and warehouse size with the last backup. Each tile opens the matching page.
- **Needs attention**: failed builds, failed checks, broken contracts, late sources and recent anomalies in one list, errors first. **See rows** runs the query for the rows that broke a check, and **Open** opens the model. The Observe item in the rail carries a badge with the number of errors.
- **Runs · last 24h**: one bar per pipeline run. The height is the duration, and failed runs are red.
- **Layers**: every model under landing, bronze, silver and gold with its status. Click one to open it.

### Build

- **Editor**: any file of the project. A model opens with its lineage above the code, an inspector beside it and build buttons below; see [Transforms](transforms.md#writing-models-in-the-web-ui). A `.dpnb` file opens as a [notebook](notebooks.md).
- **Orchestration**: jobs, their schedules and their runs. See [Orchestration Jobs](orchestration-jobs.md).
- **Git**: status, commits and branches, and **Reviews**, where you open a change from a branch.

### Data

- **Query**: ad-hoc SQL. Select part of the SQL to run only that part. Named parameters such as `$region` get an input field and are bound on the server, so a value cannot change the query. **Export CSV** writes every row, not only those shown.
- **Ask**: questions in words, answered from your metrics. See [Ask](ask.md).
- **Tables**: every table and view by schema, with column types, profile and sample rows.
- **DAG**: the graph of the models and the tables and scripts that feed them.
- **Dashboards** and **Subscriptions** (reports sent by email or Slack): see [Dashboards and Sharing](dashboards-sharing.md).
- **Data Sources**: connect databases, APIs and files. See [Connectors](connectors.md).

### Observe

- **Quality**: every check on one page, with when it ran and how it went, and a page each for freshness, profiles, assertions, contracts and anomalies. See [Quality](quality.md).
- **Performance**: slow models and advice. See [Performance](performance.md).
- **Live**: models that refresh continuously. See [Live Models](live-models.md).
- **Unit Tests**, **Schema drift** (changes in the columns of a source), **Diff** (what a rebuild would change) and **Runs** (the full run log, with errors).

### Ship

Ship is where a change is reviewed before it is merged. It shows the models a branch changes and everything downstream of them, and can build the branch in a separate copy of the warehouse to compare the data. After the merge, **Deploy** builds the base branch in an environment. See [Pull Requests](pull-requests.md) and [Environments](environments.md#deploying-to-an-environment).

### Settings

- **Settings**: theme and fonts, scheduler, secrets, users, alerts, lint rules, and memory and threads for DuckDB.
- **Masking** and **Governance**: who sees what. See [Masking](masking.md) and [Governance](governance.md).
- **Wiki**: this documentation. **Docs**: documentation generated from your own models.

## Editing SQL

Open a `.sql` file under `transform/` and the editor checks it against the
tables in your warehouse.

- **Live error markers.** As you type, the model is bound against its upstream
  tables and the errors are underlined in place: a misspelled column, a table
  that does not exist, a syntax error. Lint warnings from SQLFluff appear the
  same way, on save and after a short pause in typing. The count sits next to
  the filename above the editor.
- **Hover types.** Hover a column and the inferred type appears at the top of
  the tooltip, for the model's own output columns and for `alias.column`
  references into upstream models. Hovering a table still lists its columns,
  and hovering a macro still shows its signature.
- **Go to definition.** `Ctrl+Click` (`Cmd+Click` on macOS) or `F12` on a
  `schema.model` reference opens the file that declares it.
- **Preview a single CTE.** A `Preview` link appears above each CTE in a `WITH`
  chain. Click it, or press `Ctrl+Shift+Enter` (`Cmd+Shift+Enter`) with the
  cursor inside a CTE, to run just that step and see the rows below the editor.

| Shortcut | Action |
|---|---|
| `Ctrl/Cmd+Enter` | Preview the whole model |
| `Ctrl/Cmd+Shift+Enter` | Preview the CTE at the cursor |
| `Ctrl/Cmd+Shift+F` | Format the file (`havn lint --fix`) |
| `F12` or `Ctrl/Cmd+Click` | Go to the definition of a model reference |

Previews are capped at 100 rows. `F2` on a column renames it across downstream
models; see [Refactoring](refactoring.md).

## Project Configuration

The `project.yml` file is the central configuration. See [Configuration](configuration.md) for the full reference. Here is a minimal example:

```yaml
name: my-project
database:
  path: warehouse.duckdb
streams:
  full-refresh:
    description: "Full pipeline rebuild"
    steps:
      - seed: [all]
      - ingest: [all]
      - transform: [all]
      - export: [all]
```

A stream defined this way runs with `havn stream full-refresh`. Projects created by `havn init` use jobs in `orchestration/` instead (`havn jobs run full-refresh`); see [Pipelines](pipelines.md).

## Next Steps

- [Transforms](transforms.md): learn how to write SQL transform models
- [Pipelines](pipelines.md): configure multi-step data pipelines
- [Connectors](connectors.md): connect to external data sources
- [Quality](quality.md): add data quality checks
- [CLI Reference](cli-reference.md): full command reference
