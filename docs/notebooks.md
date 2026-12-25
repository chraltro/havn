# Notebooks

A notebook is a page of cells you run one at a time: Python, SQL, text and data loads. Use notebooks to look at data, to find out why a model fails, or as a step in a pipeline.

## Working in a Notebook

In the **Editor**, click `+` above the file list, choose the type **Notebook** and give it a name. It is saved in `notebooks/` and opens from the file list like any other file. To make one in another folder, such as `ingest/`, use `+` on that folder and end the name with `.dpnb`. The buttons at the top add **SQL**, **Code**, **Ingest** and **Markdown** cells, save the notebook, and run all cells. Cells can be dragged into another order. Changes are not saved until you press **Save**.

The Python cells of one notebook share their variables. **Run all** starts with none.

## Cell Types

A `.dpnb` file is JSON with a list of cells, each with a `type` and a `source`:

```json
{
  "cells": [
    {"type": "markdown", "source": "# Earthquakes"},
    {"type": "sql", "source": "SELECT COUNT(*) FROM landing.earthquakes"},
    {"type": "code", "source": "df = db.sql('SELECT * FROM gold.region_risk').df()\ndf.describe()"},
    {"type": "ingest", "source": "{\"source_type\": \"csv\", \"source_path\": \"data/regions.csv\", \"target_table\": \"regions\"}"}
  ]
}
```

### SQL

One or more statements, run in the warehouse. The result shows as a table.

### Code

Python, with the warehouse connection as `db` and pandas as `pd` if it is installed. The value of the last line is shown, along with anything printed.

A code cell stops after 60 seconds. It cannot read `.env` or other files whose name starts with a dot, and its SQL cannot touch the `_havn` tables or use `ATTACH`, `INSTALL`, `LOAD` or `COPY ... TO`. For work that needs those, write a script in `ingest/` or `export/`.

### Ingest

Loads one file or table into the warehouse and replaces what was there. The web UI shows it as a form. In the file it is a JSON object, not Python:

| Field | Meaning |
|-------|---------|
| `source_type` | `csv`, `parquet`, `json`, `url` or `database` |
| `source_path` | The file, the address, or the table in the other database |
| `target_table` | The table to write |
| `target_schema` | Its schema. Default: `landing` |
| `connection` | For `database`: a name from `connections:` in `project.yml` |

### Markdown

Text. It is skipped when the notebook runs.

## Notebooks in a Pipeline

A notebook in `ingest/` or `export/` works like a script there. Run it by hand:

```bash
havn run ingest/earthquakes.dpnb
```

or name it in a job:

```yaml
# orchestration/nightly.yml
name: nightly
targets:
  - ingest/earthquakes.dpnb
  - gold.*
```

The cells run from top to bottom. The first error stops the notebook, and the step fails. **Run all** in the web UI is different: it runs every cell and shows all errors.

## Finding Out Why a Model Fails

```bash
havn debug silver.customers
```

This writes `notebooks/debug_silver_customers.dpnb` with the last error, queries on the tables the model reads, the SQL of the model, and a query for each assertion that failed. Open it, run the cells, fix the model file, and build again with `havn transform`.

## From a Query to a Model

```bash
havn promote notebooks/explore.dpnb --name my_model --schema silver
havn promote query.sql --name my_model --schema gold
havn promote "SELECT * FROM bronze.data WHERE active" --name active_data --schema silver
```

`havn promote` writes `transform/<schema>/<name>.sql`. From a notebook it takes the last SQL cell. An existing file is kept unless you add `--overwrite`.

## API

| Endpoint | Role | Purpose |
|----------|------|---------|
| `GET /api/notebooks` | any | List notebooks |
| `GET /api/notebooks/open/{name}` | any | Read one |
| `POST /api/notebooks/create/{name}?title=...` | editor | Create `notebooks/{name}.dpnb` |
| `POST /api/notebooks/save/{name}` | editor | Save. Body: `{"notebook": {"cells": [...]}}` |
| `POST /api/notebooks/run/{name}` | editor | Run all cells and save the output |
| `POST /api/notebooks/run-cell/{name}` | editor | Run the code you send |
| `POST /api/notebooks/debug/{model_name}` | editor | Write a notebook for a model that fails |
| `POST /api/notebooks/model-to-notebook/{model_name}` | editor | Write a notebook with the SQL of a model |
| `POST /api/notebooks/promote-to-model` | editor | Write a model file. Body: `sql_source`, `model_name`, `target_schema`, `description`, `overwrite` |

The name is either the name of a file in `notebooks/` without `.dpnb`, or a path from the project folder such as `ingest/earthquakes.dpnb`.

`run-cell` keeps the Python variables between calls. `reset` clears them first:

```bash
curl -X POST http://localhost:3000/api/notebooks/run-cell/explore \
  -H "Content-Type: application/json" \
  -d '{"source": "SELECT 1", "cell_type": "sql", "reset": false}'
```

Notebooks run by someone who sees masked or filtered data run with those limits, and their output is not saved in the file. See [Governance](governance.md#governed-python).

## Related Pages

- [Transforms](transforms.md): SQL models
- [Python Models](python-models.md): models written in Python
- [Orchestration Jobs](orchestration-jobs.md): run notebooks and models together
