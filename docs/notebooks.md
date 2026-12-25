# Notebooks

havn includes a custom notebook format (`.dpnb`) for interactive data exploration, pipeline development, and debugging. Notebooks combine code, SQL, and markdown cells in a single file that can be executed both interactively in the web UI and as part of data pipelines.

## Notebook Format

`.dpnb` files are JSON documents with a list of cells:

```json
{
  "cells": [
    {
      "type": "markdown",
      "source": "# Earthquake Data Analysis\nExploring USGS earthquake data."
    },
    {
      "type": "code",
      "source": "import requests\nresponse = requests.get('https://earthquake.usgs.gov/...')\ndata = response.json()"
    },
    {
      "type": "sql",
      "source": "SELECT COUNT(*) FROM landing.earthquakes"
    },
    {
      "type": "ingest",
      "source": "db.execute('CREATE OR REPLACE TABLE landing.raw AS SELECT * FROM ...')"
    }
  ]
}
```

## Cell Types

### markdown

Rendered as formatted text in the web UI. Use for documentation, headers, and explanations:

```json
{
  "type": "markdown",
  "source": "## Data Quality Check\nVerify that all required columns have data."
}
```

### code

Python code cells. The `db` DuckDB connection is available, just like in ingest scripts:

```json
{
  "type": "code",
  "source": "import pandas as pd\nresult = db.execute('SELECT * FROM gold.summary').fetchdf()\nprint(result.describe())"
}
```

### sql

SQL cells that execute against the DuckDB warehouse:

```json
{
  "type": "sql",
  "source": "SELECT region, COUNT(*) AS event_count\nFROM silver.earthquake_events\nGROUP BY region\nORDER BY event_count DESC\nLIMIT 10"
}
```

SQL results are displayed as formatted tables in the web UI.

### ingest

Special code cells that write data to the warehouse. Used for data loading operations:

```json
{
  "type": "ingest",
  "source": "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\ndb.execute('CREATE OR REPLACE TABLE landing.data AS ...')"
}
```

## Using Notebooks in Pipelines

Notebooks can be used as ingest or export steps in your pipeline:

```yaml
streams:
  full-refresh:
    steps:
      - ingest: [earthquakes]      # Runs ingest/earthquakes.dpnb
      - transform: [all]
      - export: [all]
```

Place notebooks in `ingest/` or `export/` directories. havn executes all code, SQL, and ingest cells in order, providing the `db` connection.

### Pipeline Execution Rules

- Markdown cells are skipped during pipeline execution
- Code and ingest cells execute with `db` pre-injected
- SQL cells execute against the DuckDB connection
- Cell execution is sequential (top to bottom)
- Errors in any cell stop execution (for ingest notebooks)

## Interactive Execution

### Web UI

Start the web server and navigate to a notebook:

```bash
havn serve
```

The notebook UI provides:

- Cell-by-cell execution
- SQL result display as tables
- Markdown rendering
- Output capture for code cells

### Running from CLI

Execute a notebook as a script:

```bash
havn run ingest/earthquakes.dpnb
```

This runs all cells sequentially, logging output to the console.

## Debug Notebooks

havn can automatically generate debug notebooks for failed models:

```bash
havn debug silver.customers
```

This creates `notebooks/debug_silver_customers.dpnb` pre-populated with:

1. **Error description** -- The error message from the run log
2. **Upstream dependency cells** -- SQL cells querying each upstream table
3. **Failing model SQL** -- The model's SQL for interactive editing
4. **Assertion diagnostics** -- If assertions failed, cells to investigate each failure

### Debug Workflow

1. A transform fails: `havn transform` shows `silver.customers: ERROR`
2. Generate a debug notebook: `havn debug silver.customers`
3. Open in the web UI: `havn serve`, navigate to notebooks
4. Execute cells interactively to identify the issue
5. Fix the SQL model and re-run: `havn transform`

## Promoting Notebook SQL to Models

Convert a SQL query from a notebook into a proper transform model:

```bash
havn promote notebooks/explore.dpnb --name my_model --schema silver
```

This:

1. Extracts the last SQL cell from the notebook
2. Auto-detects table dependencies
3. Creates `transform/silver/my_model.sql` with proper config comments
4. Validates the new model fits in the DAG

You can also promote from a literal SQL string or file:

```bash
havn promote "SELECT * FROM bronze.data WHERE active = true" --name active_data --schema silver
havn promote query.sql --name my_model --schema gold
```

## Notebook API

### List Notebooks

```bash
curl http://localhost:3000/api/notebooks
```

### Read a Notebook

```bash
curl http://localhost:3000/api/notebooks/open/explore.dpnb
```

### Run a Cell

Sends the cell's source. The server keeps one namespace per notebook, so variables carry over between calls; `reset` clears it. `cell_type` is `code`, `sql` or `ingest`.

```bash
curl -X POST http://localhost:3000/api/notebooks/run-cell/explore.dpnb   -H "Content-Type: application/json"   -d '{"source": "SELECT 1", "cell_type": "sql", "reset": false}'
```

### Run a Whole Notebook

```bash
curl -X POST http://localhost:3000/api/notebooks/run/explore.dpnb
```

### Save a Notebook

```bash
curl -X POST http://localhost:3000/api/notebooks/save/explore.dpnb   -H "Content-Type: application/json"   -d '{"notebook": {...}}'
```

### Create a Notebook

```bash
curl -X POST "http://localhost:3000/api/notebooks/create/scratch?title=Scratch"
```

## Conversion

Two conversions are built in:

- SQL model to notebook -- `POST /api/notebooks/model-to-notebook/{model}` writes `notebooks/debug_<model>.dpnb` with the model's SQL as cells (see [Debug Notebooks](#debug-notebooks)).
- SQL cell to model -- `POST /api/notebooks/promote-to-model` writes the cell's SQL as a model file; `havn promote` does the same from the CLI.

There is no converter between `.dpnb` and `.py` files.

## Best Practices

1. **Use notebooks for exploration** -- Notebooks are ideal for ad-hoc analysis and debugging. For production transforms, promote queries to SQL model files.

2. **Keep pipeline notebooks focused** -- Notebooks in `ingest/` should do one thing: load data. Keep exploration in `notebooks/`.

3. **Use markdown cells** -- Document what each step is for in markdown cells.

4. **Debug with havn debug** -- When transforms fail, use `havn debug` instead of manually creating debug notebooks.

5. **Version control notebooks** -- `.dpnb` files are JSON and work well with git. They are part of your project.

## Related Pages

- [Transforms](transforms.md) -- SQL models (the production target for promoted queries)
- [Pipelines](pipelines.md) -- Using notebooks in pipeline steps
- [Getting Started](getting-started.md) -- Project structure overview
- [CLI Reference](cli-reference.md) -- Notebook-related commands
