# havn

havn is a self-hosted data platform, an alternative to Databricks and Snowflake for teams whose data fits on one machine. The database is **DuckDB**, transforms are **plain SQL** or Python, and ingest and export are **Python** scripts. All data lives in one file, `warehouse.duckdb`, on a machine you control.

## Quick Start

```bash
pip install havn
havn init my-project
cd my-project
havn jobs run full-refresh
havn serve
```

Or with Docker, in an empty folder:

```bash
docker run -v "$(pwd)":/project -p 3000:3000 ghcr.io/chraltro/havn \
  serve --host 0.0.0.0 --auth
```

Then open `http://localhost:3000`. With Docker as above, you create the first account there. [Getting Started](getting-started.md) goes through it step by step.

## How the Data Flows

```
Ingest scripts (.py / .dpnb)
        |
        v
  +-----------+      +----------+      +-----------+      +-----------+
  |  landing  | ---> |  bronze  | ---> |  silver   | ---> |   gold    |
  |   (raw)   |      | (cleaned)|      | (business |      |  (ready   |
  |           |      |          |      |   logic)  |      |  for use) |
  +-----------+      +----------+      +-----------+      +-----------+
        ^                                                       |
        |                                                       v
  Outside sources                                         Export scripts,
  (services, databases, files)                            dashboards, reports
```

- **landing**: raw data from ingest scripts and connectors
- **bronze**: light cleanup, such as column names, types and duplicates
- **silver**: joins, calculations and business rules
- **gold**: tables for dashboards, reports and exports

A model is one SQL file. havn finds the tables it reads in the `FROM` and `JOIN` clauses, so the order of the build comes from the SQL. Only models that changed, or read something that changed, are built again.

havn keeps its own records (what was built, run history, users) in the schema `_havn` in the same file.

## The Web UI

`havn serve` starts it. The menu on the left has these parts:

| Part | Pages |
|------|-------|
| **Home** | State of the project, recent runs, what needs attention |
| **Build** | Editor with files, models and notebooks; Orchestration (jobs); Git with status and pull requests |
| **Data** | Query, Ask, Tables, DAG, Dashboards, Subscriptions, Data Sources |
| **Observe** | Quality, Performance, Live, Unit Tests, Schema drift, Diff, Runs |
| **Ship** | Review a change, merge it, deploy it |
| **Settings** | Settings (theme, scheduler, secrets, users, alerts, lint), Masking, Governance, Wiki, Docs |

**Wiki** shows this documentation. **Docs** shows documentation made from your own models.

An assistant sidebar can answer questions about the project and change files. `havn init` writes `CLAUDE.md`, `.cursorrules` and `.github/copilot-instructions.md` into a new project, so assistants outside havn know its rules too, and `havn context` prints a summary of the project for them. [MCP Server](mcp.md) gives an assistant structured access.

## All Pages

### Getting Started

- [Getting Started](getting-started.md): install, first project, first pipeline
- [Configuration](configuration.md): everything in `project.yml`, and secrets
- [What havn Supports](limitations.md): feature by feature, and what is missing
- [Coming from Snowflake](from-snowflake.md): what things are called here
- [Upgrading](upgrading.md): what happens to the warehouse when you install a new version

### Core Concepts

- [Transforms](transforms.md): SQL models, how they are built, selecting models
- [Python Models](python-models.md): models written as a Python function
- [Macros](macros.md): Python and SQL functions for use in models
- [Packages](packages.md): share models and macros between projects
- [Pipelines](pipelines.md): ingest, transform and export, from start to end
- [Orchestration Jobs](orchestration-jobs.md): what to run and when, in YAML
- [Streams to Jobs](streams-to-jobs.md): move from the older `streams:` setting
- [Scheduler](scheduler.md): cron schedules and the file watcher
- [Notebooks](notebooks.md): cells of SQL and Python, and debugging a model
- [Refactoring](refactoring.md): rename a column in all models
- [Performance](performance.md): slow models, regressions and advice

### Data Integration

- [Connectors](connectors.md): databases, services and files
- [CDC](cdc.md): fetch only what is new
- [Streaming](streaming.md): events from webhooks and polling
- [Live Models](live-models.md): models that refresh within seconds
- [Seeds](seeds.md): small CSV tables kept with the code
- [Sources](sources.md): describe tables from outside and how fresh they must be

### Data Quality

- [Quality](quality.md): assertions, profiles, freshness and anomalies
- [Unit Tests](unit-tests.md): test a model with made-up rows
- [Contracts](contracts.md): promises about a table, in YAML
- [Lineage](lineage.md): where a column comes from and what a change affects
- [Sentinel](sentinel.md): notice when a source changes shape

### Metrics and Sharing

- [Semantic Layer](semantic-layer.md): define a metric once
- [Ask](ask.md): questions in plain language, and checked changes from agents
- [Simple View](simple-view.md): a second front end for people who do not write SQL
- [Dashboards and Sharing](dashboards-sharing.md): shared dashboards and scheduled reports

### Security

- [Authentication](auth.md): users, roles, tokens and the audit log
- [Masking](masking.md): hide the values of a column
- [Governance](governance.md): row policies, personal data, Python for limited users

### Versions and Branches

- [Environments](environments.md): dev, staging and prod
- [Branches](branches.md): a warehouse for each git branch
- [Pull Requests](pull-requests.md): review a change together with its data
- [Versioning](versioning.md): snapshots, versions and rewind

### Operations

- [Resources](resources.md): limits on memory, threads and tasks
- [Observability](observability.md): logs, health and run history
- [Telemetry](telemetry.md): Prometheus, OpenTelemetry and OpenLineage

### Reference

- [CLI Reference](cli-reference.md): every command
- [API Reference](api-reference.md): every endpoint
- [SQL API](sql-api.md): run SQL over HTTP
- [Power BI, Tableau and Excel](bi-tools.md): connect outside tools to the warehouse
- [Flight SQL](flight-sql.md): fetch many rows as Arrow
- [MCP Server](mcp.md): tools for AI agents
