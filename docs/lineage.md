# Lineage

Lineage tells where a column comes from: which columns of which tables it is computed from. havn reads it from the SQL of your models, so there is nothing to declare. The same information drives the graph of models, impact analysis, column renames, and masking that follows personal data downstream.

## In the Web UI

The **DAG** page under **Data** draws the models, the tables they read from outside, and the ingest scripts that load those tables.

- Hover over a node to highlight what it reads and what reads it.
- Click a node to see its status, row count over time, columns, column lineage and some sample rows, and to open the file.
- Search by name, or type a selector such as `+gold.orders` or `tag:daily` to show only those models, and build them from there. See [Selecting models](transforms.md#selecting-models).
- **Rewind** shows earlier runs; see [Versioning](versioning.md).

## On the Command Line

```bash
havn lineage gold.earthquake_summary
```

```
Column lineage for gold.earthquake_summary:

  region <- silver.earthquake_events.region
  total_events <- (computed)
  avg_magnitude <- silver.earthquake_events.magnitude
  latest_event <- silver.earthquake_events.event_time
```

`--json` gives the same as data. So does the API, with `GET /api/lineage/{model_name}` for one model and `GET /api/lineage` for all:

```json
{
  "model": "gold.earthquake_summary",
  "columns": {
    "region": [
      {"source_table": "silver.earthquake_events", "source_column": "region"}
    ],
    "total_events": []
  },
  "depends_on": ["silver.earthquake_events"]
}
```

## Dependencies Between Models

havn finds the tables a model reads in its `FROM` and `JOIN` clauses. When it cannot see one, because the name is built in a string or passed to a function, add it:

```sql
@depends_on bronze.customers, bronze.orders
```

The list adds to what havn finds and never removes anything.

`GET /api/dag` returns the graph as nodes and edges. `GET /api/dag/full` adds the declared sources, seeds and exposures:

| Node type | What it is |
|-----------|------------|
| `table`, `view`, `incremental`, `snapshot`, `ephemeral` | A model |
| `source` | A table that no model builds |
| `seed` | A CSV file in `seeds/` (full graph only; otherwise a `source`) |
| `ingest` | A script in `ingest/`, linked to the tables named in its `CREATE TABLE` and `INSERT INTO` statements |
| `import` | A file or table loaded with the import in **Data Sources** |
| `exposure` | Something in `exposures.yml` that reads the models (full graph only) |

## Impact Analysis

Impact analysis tells which models are affected when you change a model or a column.

Each affected column carries the clause the reference was found in. A hit with
`clause: "select"` comes from column lineage and names the downstream output
column. Python models are listed with `python` when their function names the
column. A hit in any other clause (`where`, `join`, `group`, `having`,
`qualify`, `order`, `window`) comes from the reference index and names the
upstream column as written, because a filter or a join key produces no output
column of its own. Repeated mentions inside one clause are reported once.

### CLI

```bash
# Model-level impact
havn impact silver.customers

# Column-level impact
havn impact silver.customers --column email
```

Output:

```
Impact analysis for silver.customers
  Column: email

  3 downstream model(s) affected:
    gold.customer_summary
    gold.email_analytics
    gold.marketing_segments

  Affected columns:
    gold.customer_summary.email
    gold.email_analytics.email_domain
    gold.marketing_segments.email  (where)

  Impact chain:
    silver.customers -> gold.customer_summary, gold.email_analytics
    gold.email_analytics -> gold.marketing_segments
```

Below it stands who sees the change: the dashboards, reports, saved answers,
metrics, exports and notebooks that read the model, or one made from it.

```
  Used by 1 dashboard, 1 metric:
    dashboard: Management report  through gold.customer_summary
    metric: customers
```

The model's own page in the editor has the same list under **Used by**, and so
have the DAG, Diff and Ship pages, and the question before a model is deleted.
What reads the warehouse from outside, such as Power BI, is not known to havn
unless it is declared in `exposures.yml` ([Sources](sources.md#exposures)).

JSON output:

```bash
havn impact silver.customers --column email --json
```

### API

```bash
# Model-level impact
curl http://localhost:3000/api/impact/silver.customers

# Column-level impact
curl "http://localhost:3000/api/impact/silver.customers?column=email"
```

Returns:

```json
{
  "model": "silver.customers",
  "column": "email",
  "downstream_models": [
    "gold.customer_summary",
    "gold.email_analytics"
  ],
  "affected_columns": [
    {"model": "gold.customer_summary", "column": "email", "clause": "select"},
    {"model": "gold.email_analytics", "column": "email_domain", "clause": "select"},
    {"model": "gold.marketing_segments", "column": "email", "clause": "where"}
  ],
  "impact_chain": {
    "silver.customers": ["gold.customer_summary", "gold.email_analytics"]
  }
}
```

## Everything About One Model

`GET /api/models/{model_name}/notebook-view` returns the SQL, sample rows, column lineage, and the models before and after it in one answer.

## What Lineage Gets Right

Every construct below is covered by `tests/test_lineage_conformance.py`, which
compares the output columns with DuckDB's own `DESCRIBE` of the built model, and
the sources of each column with a written expectation.

### Exact

| Construct | Note |
|---|---|
| CTE chain | Traced through every step. |
| Nested subquery in `FROM` | The subquery alias is not reported as a source table. |
| Window function | `PARTITION BY` and `ORDER BY` columns are sources of the window's output column. |
| `UNION` / `UNION ALL` | Every branch, not only the first. |
| `UNION ALL BY NAME` | Matched by name across branches. |
| `SELECT *` over a join | A name present on both sides stays two columns, named the way DuckDB names them when the model is built (`customer_id`, `customer_id_1`). |
| `SELECT * EXCLUDE (x)` | `x` is gone from the output. |
| `SELECT * REPLACE (expr AS x)` | The replacement expression is the source of `x`, not the replaced column. |
| `unnest` | The list column is the source. |
| Correlated subquery in `SELECT` | The subquery's own columns, not the whole outer scope. |
| `QUALIFY` | |
| `ASOF JOIN` | |
| `COLUMNS('regex')` | Needs a connection, see below. |
| `GROUP BY ALL` | `COUNT(*)` correctly has no column source. |
| Recursive CTE | An anchor of constants correctly has no column source. |
| `UNPIVOT` | The `NAME` and `VALUE` outputs map to every unpivoted column. |

### Approximate

| Construct | What it does |
|---|---|
| Struct dot `s.field`, bracket `s['field']` | Resolves to the struct column `s`. The field name survives in the output column name, but lineage does not point inside the struct. |
| `PIVOT` | The grouping columns are exact. Each pivoted output column maps to the `ON` and `USING` columns together; per-value lineage through a pivot is not planned. |
| `LATERAL` | Over-broad, never wrong. sqlglot gives a `LATERAL` body no scope of its own, so the correlation predicate's columns come along with the projection. The real source is always in the result. |

### Not traced by lineage at all

- **Columns used only in `WHERE`, `JOIN ... ON`, `GROUP BY`, `HAVING`, `QUALIFY` or `ORDER BY`.** They feed no output column, so by construction they have no lineage entry. Impact analysis finds them through the reference index instead and labels each hit with the clause it was found in, so a filter-only column is still reported as affected.
- **Dynamic SQL.** SQL built up as a string in a Python ingest script is invisible.

## What Lineage Needs

- **A column catalog, for `SELECT *`.** Star expansion needs to know what the star stands for. Pass a live connection, or a catalog from `fetch_column_catalog()`, or an inferred schema from the bind pass. With none of the three, an unexpandable star is reported as a single source with `"resolved": false` and a `source_column` of `*`.
- **A bound or built upstream, for types and unbuilt models.** The catalog only knows models that have been built. `havn validate` runs the bind pass, which resolves a model's schema without building it; that schema feeds lineage for the same models.
- **A live connection, for `PIVOT` and `COLUMNS('regex')`.** Only the database can enumerate the output columns of a dynamic pivot or a regex column selector, because the column names depend on the data and on the catalog. A pre-fetched catalog is not enough for these two; every other construct gives identical results from a catalog and from a connection.

## Related Pages

- [Refactoring](refactoring.md): rename a column in every model that reads it
- [Governance](governance.md): masking and row policies that follow lineage
- [Transforms](transforms.md): how models are written and selected
- [Sentinel](sentinel.md): which models a change in a source affects
