# CLAUDE.md -- Agent Instructions for havn

## What is havn?

havn is a self-hosted data platform -- a Nordic alternative to Databricks/Snowflake. It uses **DuckDB** for OLAP analytics, **plain SQL** for transforms, and **Python** for ingest/export scripts. All data lives in a single `warehouse.duckdb` file. No data leaves the machine. Data in safe waters.

## Quick Reference

```bash
# Install
pip install -e .              # from source
pip install -e ".[dev]"       # with test deps (pytest, httpx/httpx2)

# Build frontend
cd frontend && npm install && npm run build

# Run tests
pytest tests/

# Lint SQL
havn lint                       # check
havn lint --fix                 # auto-fix (refused inside havn_packages/)

# Common commands
havn init my-project            # scaffold new project
havn validate                   # structure, DAG, bind pass + contract columns
havn validate --no-bind         # skip the bind pass
havn validate --schema-drift    # also warn when a model's output shape moved
havn transform                  # build all SQL models
havn transform --force          # force rebuild (ignore cache)
havn transform +gold.orders     # graph selectors: +x, x+, +x+, n+x, x+n, @x
havn transform 'gold.fct_*'     # fnmatch wildcards (quote them)
havn transform tag:daily        # tag:, path:, config.<key>:, state:modified
havn transform state:modified+  # what changed, plus downstream
havn transform -s tag:daily -x tag:expensive   # --select / --exclude
havn transform gold.events --event-time-start 2024-01-01 --event-time-end 2024-03-01  # microbatch backfill
havn transform gold.orders --defer   # read unbuilt upstreams from the environment's defer target
havn transform gold.orders --defer-snapshot   # same, via a copy, when the target is open for writing
havn ls '+gold.orders'          # dry-run a selector (schema, materialization, tags)
havn ls state:modified+ --names # bare names, one per line, for piping
havn query "SELECT 1"           # ad-hoc SQL
havn tables                     # list warehouse objects
havn serve                      # start web UI on :3000
havn serve --auth               # with authentication
havn run ingest/example.py      # run a script
havn jobs run full-refresh      # run full pipeline
havn history                    # show run log
havn env use prod               # switch environment
havn env list                   # show all environments
havn deploy prod --plan         # what deploying main to prod would rebuild
havn deploy prod                # deploy main to prod (rolls back on failure)
havn env show                   # active environment, defer target and whether it is readable
havn diff gold.orders           # diff a single model
havn diff                       # diff changed models + downstream
havn diff --full                # show all changed rows, not just samples
havn rename-column silver.customers customer_id cust_id   # rename across downstream models
havn rename-column silver.customers customer_id cust_id --dry-run  # list the sites, write nothing
havn rename-column silver.customers customer_id cust_id --force    # rename past the blockers
havn macros                     # list registered SQL macros
havn packages install           # install packages: from project.yml into havn_packages/
havn packages install --upgrade # re-resolve each rev instead of using the lock
havn packages list              # installed packages: rev, commit, model + macro counts
havn packages remove crm        # delete a package checkout and its lock entry
havn ls package:crm             # package: selector (package: alone = your own models)
havn registry list              # questions the simple view has learned, for review
havn registry approve <id>      # offer one to every workspace on the registry
havn ai usage --month 2026-12   # simple view and Ask: model tokens per day and model
havn test                       # run model unit tests (tests/unit/*.yml)
havn test --model silver.customers -v   # one model, with row diffs
havn check                      # validate + assertions + contracts + unit tests
havn contracts                  # run contracts/*.yml (assertions + declared columns)
havn metrics                    # list semantic-layer metrics (metrics/*.yml)
havn metrics query revenue --by region --grain month   # query a metric
havn mcp                        # start MCP stdio server for AI agents
havn backup                     # create verified backup
havn backup --keep 10           # backup with retention
havn backup-list                # list tracked backups
havn backup-verify <path>       # verify backup integrity
havn backup-restore <path>         # restore from backup
havn branch status              # branch warehouse: local, deferred, stale models
havn branch build               # build what this branch changed, against the base
havn branch diff --markdown     # data diff vs the base (what CI posts on a PR)
havn rls list                   # row-level security policies
havn pii                        # PII classifications, explicit and inherited
havn reports send weekly        # deliver a scheduled report now
havn ask "revenue by region"    # answer from metrics/*.yml
havn changes list               # agent change sets and their verification
havn perf                       # slow models, regressions, advice
havn perf --critical-path       # what set the last run's duration
havn live                       # run live models in the foreground
```

## Project Structure

```
src/havn/                       # Python package (the platform itself)
  cli/                          # Typer CLI — commands split into modules
  config.py                     # project.yml parsing, scaffold templates
  engine/
    database.py               # DuckDB connection, metadata tables
    transform/                # SQL DAG engine with change detection
                              #   bind.py: shadow-catalog bind pass (DuckDB binder)
                              #   ctes.py: CTE enumeration + preview slicing
                              #   columns.py: persisted per-model column schemas
    runner.py                 # Python script executor (ingest/export)
    macros.py                 # Python SQL macros (@macro → DuckDB UDFs)
    explain.py                # Query plan parsing (EXPLAIN/EXPLAIN ANALYZE)
    anomaly.py                # Statistical anomaly detection
    diff.py                   # 3-mode diff engine (single/changed/all)
    selectors.py              # Graph selectors (+x, x+, @x, tag:, state:modified)
    rename.py                 # Column rename: reference index, edit plan, atomic multi-file write
    defer.py                  # Defer: attach another environment read-only, rewrite unbuilt refs
    auth.py                   # Token auth, RBAC (admin/editor/viewer)
    secrets.py                # .env secrets management
    scheduler.py              # Cron scheduler (SchedulerThread) + file watcher
    importer.py               # Data import wizard (CSV, Parquet, DB)
    masking_rewriter.py       # Pre-query SQL masking (alias bypass prevention)
    write_queue.py            # Write queue + read pool for DuckDB connections
    query_governor.py         # Query timeout enforcement via DuckDB interrupt()
    backup.py                 # Verified backup/restore with integrity checks
    semantic.py               # Semantic layer (metrics/*.yml → SQL compiler)
    packages.py               # Package install/lock (havn_packages/, havn_packages.lock)
    unit_tests.py             # Model unit tests (tests/unit/*.yml loader + runner)
    sql_rewrite.py            # Table-reference rewriter (mocks, ephemeral, defer)
    sql_safety.py             # Shared read-only SQL validation
    governed_query.py         # The governed read path every read-only query goes through
    governance/               # Masking + row policies, lineage inheritance, governed Python
    row_policies.py           # Row-level security policies (_havn.row_policies)
    branches.py               # Warehouse per git branch (resolution, build, diff)
    sharing.py / reports.py   # Published dashboards, scheduled reports
    ai/                       # havn ask (spec, providers, catalog, eval)
    changesets/               # Verified agent change sets
    perf/                     # Performance advisor (capture, regression, advice)
    telemetry/                # Prometheus, OpenTelemetry, OpenLineage
    live/                     # Live models (sources, runner, refresh)
    transform/python_models.py # Python models (@model in transform/**/*.py)
    notebook/                 # .dpnb notebook execution
    docs.py                   # Markdown doc generator
  mcp/                          # MCP stdio server for AI agents (havn mcp)
  lint/
    linter.py                 # SQLFluff integration
  server/
    app.py                    # FastAPI app assembly, middleware, lifespan
    deps.py                   # Shared dependencies: auth, permissions, connections
    routes/                   # 33 route modules, ~250 endpoints

frontend/                     # React + Vite SPA
  src/
    App.jsx                   # Main app, tab routing
    api.ts                    # API client (fetch wrapper)
    Editor.jsx                # Monaco code editor
    FileTree.jsx              # Project file browser
    QueryPanel.jsx            # Ad-hoc SQL runner
    TablesPanel.jsx           # Table browser
    DAGPanel.jsx              # Model dependency graph
    ...                       # ~60 files total

tests/                        # pytest test suite
  test_transform.py           # SQL DAG + change detection
  test_runner.py              # Script execution
  test_api.py                 # FastAPI endpoints (TestClient)
  test_auth.py                # Authentication + RBAC
  test_config.py              # Config parsing
  test_secrets.py             # Secrets management
  test_scheduler.py           # Scheduler
  test_docs.py                # Doc generation
  test_importer.py            # Data import
  test_notebook_runner.py     # Notebook execution
  test_masking_rewriter.py    # Pre-query masking rewriter
  test_backup.py              # Backup/restore
  test_query_governor.py      # Query timeouts
  test_e2e_api.py             # End-to-end API tests
  test_connectors_warehouse.py # Warehouse migration connectors
  test_semantic.py            # Semantic layer (metrics)
  test_unit_tests.py          # Model unit tests (loader, runner, CLI, API)
  test_sql_rewrite.py         # Table-reference rewriter
  test_defer.py               # Defer (two warehouses, the file lock, snapshot mode)
  test_mcp_server.py          # MCP server
  test_selectors.py           # Graph selectors + @config tags
  test_rename.py              # Column rename index, plan, apply, CLI and API
  test_packages.py            # Packages: install, lock, namespacing, macros, CLI, API
```

## Architecture

```
User project layout (created by `havn init`):
  ingest/         Python scripts (or .dpnb notebooks)
  transform/
    bronze/       Light cleanup SQL
    silver/       Business logic SQL
    gold/         Consumption-ready SQL
  export/         Python scripts (or .dpnb notebooks)
  notebooks/      .dpnb interactive notebooks
  macros/         Python SQL macros (auto-registered as DuckDB UDFs)
  metrics/        Semantic-layer metric definitions (YAML)
  tests/unit/     Model unit tests (fixture rows in, expected rows out)
  havn_packages/  Installed packages (gitignored; rebuilt by `havn packages install`)
  project.yml     Config: connections, lint, alerts, packages
  havn_packages.lock  Resolved commit per package (committed)
  .env            Secrets (never committed)
  .havn-env       Active environment (local, not committed)
  warehouse.duckdb   Single-file DuckDB database

Internal DuckDB schemas:
  landing/        Raw data from ingest scripts
  bronze/         Cleaned data
  silver/         Business logic
  gold/           Consumption-ready
  _havn/   Metadata (model_state, run_log, users, tokens)
```

## Key Conventions

### SQL Transform Files

Every `.sql` file in `transform/` follows this convention:

```sql
@config materialized=table, schema=silver

SELECT
    c.customer_id,
    c.name,
    COUNT(o.order_id) AS order_count
FROM bronze.customers c
LEFT JOIN bronze.orders o ON c.customer_id = o.customer_id
GROUP BY 1, 2
```

- `@config` sets materialization (`view` / `table` / `incremental` / `ephemeral` / `snapshot`) and schema. Other useful keys: `unique_key`, `incremental_strategy` (`delete+insert` / `merge` / `append` / `microbatch`), `incremental_filter`, `partition_by`, `on_schema_change` (`append_new_columns` / `ignore` / `fail` / `sync_all_columns`), `tags` (comma list, for `tag:` selectors; deliberately not hashed, so retagging does not rebuild). Snapshot models (SCD2 row history) add `strategy` (`check` / `timestamp`), `updated_at`, `check_cols`, `hard_deletes` (`ignore` / `invalidate` / `new_record`); these are row-history models and are unrelated to `havn snapshot` / `havn rewind`, which are whole-warehouse restore points. `incremental_strategy=microbatch` adds `event_time`, `batch_size` (`hour` / `day` / `month` / `year`), `begin` and `lookback`; the model filters itself on the `{start}` and `{end}` placeholders, each window is its own transaction, and per-window state lives in `_havn.batch_state`.
- Dependencies are auto-extracted from `FROM` and `JOIN` clauses via `sqlglot`. You only need `@depends_on` when the parser can't see the reference (e.g. a model name passed through a function or constructed in a string).
- Folder name is the default schema (e.g., `transform/bronze/` → `schema=bronze`); override with `schema=` in `@config`.
- Other directives: `@description <text>` for model docs, `@assert <expr>` for data-quality assertions (one per line, runs after build), `@col <name>: <text>` for column-level docs.
- Parenthesised form is also accepted: `@config(materialized=table, schema=silver)`.
- Legacy `-- config:` / `-- depends_on:` / `-- assert:` lines still parse (back-compat) but new code should use the `@`-prefixed form.
- No Jinja, no templating -- just plain SQL (use Python macros for reusable logic).
- Change detection uses SHA256 hash of normalized SQL content + transitive upstream hashes.

### Python Models

A `.py` file under `transform/` with an `@model` function is a model:

```python
# transform/gold/order_stats.py
from havn import model

@model(materialized="table", tags=["daily"])
def order_stats(ref):
    return ref("silver.orders").aggregate("region, count(*) AS n")
```

- Parameters by name: `db`, `ref`, `this`, `is_incremental`. Return a DuckDB relation, pandas/polars DataFrame or pyarrow table.
- `@model(...)` arguments must be literals (read without running). `view`, `ephemeral` and microbatch are refused. Files starting with `_` are helpers.
- See `docs/python-models.md`.

### Governance directives

- `@pii col[, col]` classifies output columns; classifications and masking follow column lineage downstream.
- `@declassify col: reason` / `@declassify rows: reason` stops inheritance (aggregated or hashed columns).
- Live models: `@config live=true` (incremental or view), `{watermark}` in `incremental_filter`, `cdc_op=` / `cdc_seq=` / `cdc_deletes=` for CDC apply. See `docs/live-models.md`.

### Python SQL Macros

Python functions in `macros/` are auto-registered as DuckDB UDFs, callable directly in SQL:

```python
# macros/utils.py
from havn import macro

@macro
def mask_email(email: str) -> str:
    """Mask the local part of an email, keep domain."""
    if not email or "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    return f"***@{domain}"
```
```sql
-- transform/silver/customers.sql
SELECT customer_id, mask_email(email) AS email FROM bronze.customers
```

- `@macro` decorator marks functions for registration as scalar UDFs
- Type hints map to DuckDB types (str→VARCHAR, int→INTEGER, float→DOUBLE, etc.)
- `.sql` files in `macros/` with `CREATE MACRO` also supported
- `havn macros` lists all available macros

Use `@table_macro` for functions that return multiple rows (called with `FROM` in SQL):

```python
# macros/utils.py
from havn import table_macro

@table_macro(schema={"id": "INTEGER", "name": "VARCHAR", "active": "BOOLEAN"})
def active_users(status: str) -> list:
    """Return users filtered by status. Called as: SELECT * FROM active_users('all')"""
    rows = [{"id": 1, "name": "Alice", "active": True}, {"id": 2, "name": "Bob", "active": False}]
    if status != "all":
        rows = [r for r in rows if r["active"] == (status == "active")]
    return rows
```
```sql
SELECT * FROM active_users('active')
```

- `schema=` declares output columns and DuckDB types -- required (or inferred from first row)
- Each dict in the returned list is one row; keys are column names
- No pyarrow required -- uses DuckDB's native SQL TABLE MACRO + json_each internally

### Packages

Shared models and macros are installed from a git repo or a local directory:

```yaml
# project.yml
packages:
  - name: crm
    git: https://github.com/example/havn-crm.git
    rev: v1.4.0        # tag, commit or branch; a branch warns (it is not a pin)
```

- `havn packages install` clones into `havn_packages/<name>/` and writes
  `havn_packages.lock` (the resolved commit per package). The lock is committed;
  `havn_packages/` is gitignored. A later install uses the lock unless `--upgrade`.
- A package's schemas are prefixed: `silver.customers` in package `crm` becomes
  `crm_silver.customers`. References inside the package to its own models are
  rewritten at discovery time; references to anything else are left as written.
  Project models reference the namespaced name.
- A package may ship `havn_package.yml` at its root (`name`, `version`,
  `requires_havn`, and `schemas:` to override the prefix per schema).
- `discover_all_models(project_dir, config)` in `engine/transform/discovery.py`
  is the multi-root entry point; `discover_models(transform_dir)` remains the
  single-directory primitive. Anything that lists or builds the DAG for the
  whole project uses the former, including sentinel, Pipeline Rewind, both
  notebook paths, unit tests and `check_freshness(include_sources=True)`.
  The primitive is right only where one directory is genuinely meant, such as
  `engine/pr.py` diffing two checkouts.
- `havn lint` does not walk `havn_packages/`, and `--fix` pointed inside one
  is refused: the next install would overwrite it.
- Package macros register between the stdlib and the project, under module names
  `havn_macros.<pkg>.<stem>`.

See `docs/packages.md`.

### Simple View

A second front end at `/simple` for people who do not write SQL, off unless
`simple_view.enabled` is true in `project.yml`. See `docs/simple-view.md`.

- `engine/wizard/` holds the flows (`flows/new_source.py`, `flows/new_question.py`),
  plan checks (`plan.py`), reconciliation (`reconcile.py`), the ready questions
  (`library/`) and the registry (`registry.py`, `havn registry`). Routes: `server/routes/wizard.py` and `simple.py`.
- `engine/ai/gate.py` is the only code that may turn table contents into model
  input. A column with no decision is hidden. `tests/test_ai_gate.py` and `tests/test_wizard_core.py` check this.
- The model is called only through `engine/wizard/llm.py`, from a session's
  background job, never from a request handler. It returns JSON; SQL from it reaches
  the warehouse through a change set. Python from a model is never run.
- A user with the attribute `simple_only: true` gets 403 outside the simple view.
  `engine/wizard/access.py` lists the paths they may open; a new one is closed until listed.
- `frontend/src/simple/` imports nothing from `App.jsx` and calls only
  `/api/simple/`, `/api/wizard/` and `/api/auth/`. All its text is in `strings.ts`,
  in nb and en.
- End to end: `cd frontend && npx playwright test simple-view` starts its own server.

### Python Script Convention

Ingest and export scripts are plain Python with a `db` (DuckDB connection) pre-injected:

```python
# A DuckDB connection is available as `db` — just write top-level code
db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE OR REPLACE TABLE landing.data AS SELECT * FROM ...")
```

- Scripts run as top-level code with `db` pre-injected (no wrapper function needed)
- Legacy `def run(db)` scripts are still supported (backward compatible)
- `.dpnb` notebooks can also be used as ingest/export pipeline steps
- Scripts prefixed with `_` are skipped
- Ingest failures stop the pipeline (data integrity)
- `stdout`/`stderr` are captured and logged

### project.yml

```yaml
name: my-project
database:
  path: warehouse.duckdb
connections:
  prod_postgres:
    type: postgres
    host: ${DB_HOST}          # env var expansion via .env
    password: ${DB_PASSWORD}
lint:
  dialect: duckdb
```

Pipelines are defined as YAML job files in `orchestration/`:

```yaml
# orchestration/full-refresh.yml
name: full-refresh
targets:
  - gold.*
  - export/earthquake_report.py
resolve: upstream
retry: 1
# schedules:
#   - "0 6 * * *"
```

## Development Workflow

### Running Tests

```bash
pytest tests/                    # all tests
pytest tests/test_transform.py   # specific file
pytest tests/ -v                 # verbose
pytest tests/ -x                 # stop on first failure
```

Tests use temporary DuckDB databases (in-memory or tmp files). No external services needed.

### Making Backend Changes

1. Source is in `src/havn/`
2. CLI commands are in `cli/` -- each `@app.command()` function maps to a `havn <command>`
3. Engine logic is in `engine/` -- transform/ is the core SQL DAG engine
4. API endpoints are in `server/routes/` -- FastAPI with Pydantic models; `server/app.py` only assembles the routers
5. Run `pytest tests/` after changes

### Making Frontend Changes

1. Source is in `frontend/src/`
2. React 19 + Vite; components are JSX, with TypeScript for api.ts and the contexts
3. Monaco editor for code editing
4. API client in `api.ts` (thin fetch wrapper)
5. Dev server: `cd frontend && npm run dev` (port 5173, proxies /api to 3000)
6. Build: `cd frontend && npm run build`

### Adding a New CLI Command

1. Add `@app.command()` function in `src/havn/cli/` (new file or existing module)
2. Import engine modules lazily (inside the function body)
3. Use `_resolve_project()` for project dir resolution
4. Use `rich` Console for output formatting
5. Add corresponding API endpoint in `server/routes/` if needed
6. Add tests in `tests/`

### Adding a New SQL Model

Create a `.sql` file in the appropriate `transform/` subdirectory:

```sql
@config materialized=table, schema=gold

SELECT * FROM silver.dim_customer WHERE active = true
```

Run `havn transform` to build it.

## MemPalace (Project Memory)

This repo is indexed by MemPalace -- 6,823 drawers across 7 rooms (`src`, `frontend`, `testing`, `documentation`, `landing`, `general`, `design`), wing `havn`. Registered as an MCP server (`mempalace`); tools auto-load at session start. Palace data lives in `~/.mempalace/` (outside the repo). The repo-local `mempalace.yaml` + `entities.json` are gitignored.

### Use it actively

**Before you Grep, Glob, or Read to figure out "where does X live?" or "how does Y work?" -- search the palace first.** It is hybrid semantic + BM25 + cross-reference, built for exactly these queries and orders of magnitude cheaper than loading many files.

1. **Session start:** call `mempalace_status` once to see the palace overview, then `mempalace_wake-up` when you need the ~800-token L0/L1 grounding bundle.
2. **"Where is the X implementation?"** → `mempalace_search "X"` (keep the query short and literal -- the retriever does the expansion). Add `wing: "havn"`, and `room: "src"` / `"frontend"` / `"testing"` when you know the area. The returned drawers contain the code verbatim; you usually don't need to Read the file afterwards.
3. **"How does X interact with Y?"** → search for the concept, then follow `mempalace_traverse` / `mempalace_follow_tunnels` on the returned drawers to walk the cross-reference graph.
4. **Design decisions, rationale, past incidents** → use `mempalace_kg_query` for structured facts; `mempalace_search` for prose (READMEs, `docs/`, `docs/internal/`).
5. **Recording what you learn:** when you discover something non-obvious during a task (a gotcha, a non-intuitive dependency, a fix rationale), call `mempalace_kg_add` so the next session doesn't rediscover it. When a fact becomes wrong, `mempalace_kg_invalidate` the old one.

### After non-trivial changes

Re-mine so the palace reflects reality. It's incremental (SHA256-keyed, only re-chunks changed files):
```bash
mempalace mine .
```
Do this after large refactors, new features, or whenever `git diff --stat` shows many files touched. Small edits can wait.

### CLI fallback (MCP unavailable)

```bash
mempalace search "query"                     # semantic + BM25
mempalace search "query" --wing havn         # scope to this repo
mempalace wake-up                            # ~800-token grounding
mempalace status                             # drawer/room counts
mempalace mine .                             # re-index changed files
```

### Guardrails

- Search results are a starting point, not the final truth. **Verify against the current code** before recommending a function, flag, or file path -- the palace can lag real-time edits by one mine cycle.
- Keep queries short and use the repo's own vocabulary (e.g. `"masking rewriter"`, not `"SQL query rewriting for PII redaction"`). Over-paraphrased queries miss.
- If the first query misses, try: (a) a shorter variant, (b) adding `room` scope, (c) switching to an exact symbol/filename string. Don't try five variants of the same paraphrase.

## Code Style

- Python 3.10+, type hints used throughout
- `from __future__ import annotations` in all modules
- Imports: stdlib → third-party → local (standard Python convention)
- Rich library for terminal formatting
- Lazy imports in CLI commands (faster startup)
- SQLFluff config in `pyproject.toml` -- DuckDB dialect, keywords UPPER, identifiers lower

## Testing Patterns

- Tests use `tmp_path` fixture for temp databases
- API tests use FastAPI's `TestClient` (backed by httpx/httpx2 via starlette)
- No mocking of DuckDB -- tests use real (temporary) databases
- Test files mirror source structure: `test_transform.py` tests `engine/transform.py`

## Common Tasks for Agents

### "Add a new ingest source"
1. Create `ingest/source_name.py` with top-level code that uses `db`
2. Load data into `landing.table_name`
3. Add SQL transforms in `transform/bronze/` → `silver/` → `gold/`
4. Add the script to a job in `orchestration/` if it should run with the pipeline
5. Test with `havn run ingest/source_name.py` then `havn transform`

### "Add a new API endpoint"
1. Add Pydantic request/response models in the relevant `server/routes/<area>.py`
2. Add `@router.post("/api/...")` or `@router.get("/api/...")` handler
3. Use `_require_permission(request, "read"|"write"|"execute")` for auth
4. Always use `connect()`/`conn.close()` pattern with try/finally
5. Add test in `tests/test_api.py`

### "Fix a SQL model"
1. Edit the `.sql` file in `transform/`
2. Run `havn transform` -- change detection will rebuild only changed models
3. Use `havn transform --force` to rebuild everything
4. Validate with `havn query "SELECT * FROM schema.table LIMIT 10"`

### "Debug a failed pipeline"
1. Check `havn history` for recent failures
2. Look at error messages in the run log
3. Run individual steps: `havn run ingest/script.py`, then `havn transform`
4. Use `havn query` to inspect data at each layer
