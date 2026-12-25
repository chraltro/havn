# Sources

A source is a table that comes from outside: an ingest script, a connector or another program fills it, and your models read it. havn finds the sources in your models by itself. Describe them in `sources.yml` when you want descriptions in the documentation, checks on column names, and a limit for how old the data may be.

## Declaring Sources

`sources.yml` is a file of its own, next to `project.yml`:

```yaml
# sources.yml
sources:
  - name: crm
    schema: landing
    description: Customers and orders from the CRM
    connection: prod_postgres
    freshness_hours: 24
    tables:
      - name: customers
        description: One row per customer
        loaded_at_column: updated_at
        columns:
          - name: customer_id
            description: Primary key
          - name: email
            description: Email address
      - name: orders
        loaded_at_column: order_date
```

For the source:

| Key | Default | Meaning |
|-----|---------|---------|
| `name` | required | Name of the source |
| `schema` | `landing` | The schema its tables are in |
| `description` | | Text for the documentation |
| `connection` | | The connection in `project.yml` it comes from. Only for information |
| `freshness_hours` | | The highest age of the data, in hours |
| `tables` | | The tables, as below |

For each table:

| Key | Meaning |
|-----|---------|
| `name` | Table name |
| `description` | Text for the documentation |
| `loaded_at_column` | A timestamp column that says how new the data is |
| `columns` | A list of `name` and `description` |

## What a Declaration Does

- `havn check` accepts the table as a known upstream, also before it has been loaded for the first time.
- `havn check` accepts the declared columns. Together with the columns the table has in the warehouse, they are what a model may read from it.
- The descriptions appear in the generated documentation (the **Docs** page, and `havn docs`).
- `freshness_hours` is used by the API below.

## Freshness

```bash
curl http://localhost:3000/api/sources/freshness
```

```json
[
  {
    "source": "crm",
    "table": "landing.customers",
    "sla_hours": 24,
    "last_loaded": "2025-01-14 06:00:00",
    "hours_ago": 28.5,
    "is_stale": true
  }
]
```

`last_loaded` is the highest value of `loaded_at_column`. Without that column, or when it is empty, it is the last successful run in `_havn.run_log` with the table as its target. A table that was never loaded counts as stale. Sources without `freshness_hours` are left out.

Nothing else reads `freshness_hours`. In particular, `havn freshness --sources` reports on the `@source_freshness` lines in your models, which fail a build when the source is too old. See [Transforms](transforms.md).

To be told when a source changes its columns, see [Sentinel](sentinel.md).

## Exposures

An exposure is the other end: something that reads your tables, such as a report or another system. List them in `exposures.yml`:

```yaml
# exposures.yml
exposures:
  - name: sales_dashboard
    description: Sales figures for the management
    owner: analytics
    type: dashboard
    url: https://bi.example.com/sales
    depends_on:
      - gold.daily_revenue
      - gold.customer_summary
```

Exposures appear in the generated documentation. The [performance advice](performance.md) also counts them as use, so it does not suggest to drop a table that an exposure needs.

## API

| Endpoint | Purpose |
|----------|---------|
| `GET /api/sources` | The declared sources with their tables and columns |
| `GET /api/sources/freshness` | Age of each source that has a limit |
| `GET /api/exposures` | The declared exposures |
| `GET /api/dag/full` | The graph of models with sources, seeds and exposures as nodes |

The **DAG** page in the web UI shows the tables your models read from outside at the start of the graph, whether you declared them or not. It does not show exposures.

## Related Pages

- [Connectors](connectors.md): load the tables
- [Seeds](seeds.md): small tables from CSV files in the project
- [Quality](quality.md): freshness of the models
- [Lineage](lineage.md): follow a column from source to result
