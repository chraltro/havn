# Change Data Capture (CDC)

A sync that fetches a whole table every time gets slower as the table grows. With change data capture, havn remembers how far it came and fetches only what is new.

## Loading by a Watermark Column

The database connectors (PostgreSQL, MySQL, Snowflake, BigQuery, Redshift and Databricks) take a `cdc_column`. Pick a column that only goes up, such as `updated_at` or an id:

```bash
havn connect postgres --name crm --host db.example.com --database crm --user ro --password secret \
  --tables customers,orders --set cdc_column=updated_at
```

The column must exist in every table you choose. If your tables need different columns, set up one connector for each group, or edit the generated script in `ingest/`.

What the script does:

1. The first run loads the whole table and stores the highest value of the column, the watermark.
2. Later runs fetch the rows where the column is higher than the watermark, and add them to the table.

New rows are added and nothing is replaced. A row that changed in the source therefore appears twice in `landing`, once for each version. Keep the latest one in the bronze model:

```sql
@config materialized=table, schema=bronze

SELECT *
FROM landing.customers
QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY updated_at DESC) = 1
```

Rows deleted in the source are not noticed, and neither are rows that arrive with an older value than the watermark. For a table where rows change, name its key as well.

## Tables Where Rows Change

With a `key_column` the table here follows the one in the source: one row for each key, as it is now.

```bash
havn connect postgres --name crm --host db.example.com --database crm --user ro --password secret \
  --tables customers,orders --set cdc_column=updated_at --set key_column=id
```

| Setting | What it does |
|---|---|
| `key_column` | The column that tells the rows apart. Write several with a comma between, such as `order_id,line_no`. |
| `compare_days` | Days between the loads that fetch the whole table. The default is 7, and 0 is never. |

1. A row that changed takes the place of the one you have.
2. A load begins one day before the last one ended, when the column holds a time or a date. A row that was committed late in the source is found then. Rows without a value in the column are fetched every time.
3. Every `compare_days` days the whole table is fetched and replaces yours. That is when rows deleted in the source go. In between they are still here.

A load is refused, and the table left as it was, if two rows have the same key or a row has none. The rows and the watermark are saved together, so a load that is broken off is done again from the same place.

Leave `key_column` out for a log or a list of events, where rows are only ever added. For a table you connected without it, edit the connection under **Data Sources**. The next load then fetches everything once.

If the source gets a new column, the table gets it too, and older rows have no value in it. If one table fails, the others are still loaded and the run fails at the end.

Without a `cdc_column` the script replaces the whole table on every run. That is the simplest choice for small tables.

## REST APIs

The REST API connector can ask for new data only, in two ways:

- The generated ingest script sends the time of the last run in the query parameter you name in `since_param`.
- `havn poll` sends the highest value of a field in the answer (`watermark_field`). See [Streaming Ingestion](streaming.md#polling-a-rest-api).

## In Your Own Script

An ingest script can use the same bookkeeping. For a file that is loaded again only when it has changed:

```python
# ingest/transactions.py
from pathlib import Path
from havn.engine.cdc import CDCTableConfig, sync_table_file

result = sync_table_file(
    db, "files", CDCTableConfig(name="transactions"), "landing", Path("data/transactions.csv")
)
print(result.status, result.rows_synced)   # "skipped" when the file is unchanged
```

It reads CSV, Parquet and JSON files. For a watermark of your own, use `get_watermark` and `update_watermark` from the same module.

## Seeing and Resetting the State

```bash
havn cdc status                                        # every table and its watermark
havn cdc status --connector postgres_sync
havn cdc reset --connector postgres_sync --table landing.customers
havn cdc reset --connector postgres_sync               # every table of the connector
```

The generated scripts use the name of the type, such as `postgres_sync` or `snowflake_sync`, and the full name of the table. `havn cdc status` shows both. After a reset the next run loads the whole table again and replaces it.

In the web UI, **Data Sources** (under **Data**) has the same list, with a button to reset.

| Endpoint | Permission | Purpose |
|----------|------------|---------|
| `GET /api/cdc` | read | The state of every table |
| `GET /api/cdc/{connector_name}` | read | The state of one connector |
| `POST /api/cdc/{connector_name}/reset` | write | Forget every watermark of a connector |

The state is stored in `_havn.cdc_state`: `connector_name`, `table_name`, `cdc_mode`, `watermark_value`, `file_mtime`, `last_sync_at`, `rows_synced` and `compared_at`, which is when the whole table was last fetched.

`cdc_mode` records how a table was fetched: `high_watermark`, `file_tracking` or `full_refresh`. It is not a setting. havn reads no `cdc_mode` or `cdc_column` for single tables from `project.yml`; what a sync does is decided by its script in `ingest/`.

## Good to Know

- The source should have an index on the watermark column, or every sync reads the whole table there.
- Without a `key_column`, a row that is saved with an older value than the watermark is never fetched. This happens when a long transaction in the source commits late. With one, it is fetched if it is less than a day late, and otherwise the next time the whole table is.
- A connector sync does not wake a [live model](live-models.md). Add `advance_source` to the script if one reads the table; see [Sources, sequences and watermarks](live-models.md#sources-sequences-and-watermarks).

## Related Pages

- [Connectors](connectors.md): set up the source
- [Streaming Ingestion](streaming.md): events instead of a schedule
- [Live Models](live-models.md): apply inserts, updates and deletes to a table
- [Sentinel](sentinel.md): notice when the source changes its columns
