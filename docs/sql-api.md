# SQL API

Run SQL over HTTP and fetch the result, in the same shape as the statement APIs of Databricks and Snowflake. A short query answers at once. A long one gives you an id to ask for later.

## Run a Statement

```bash
curl -X POST http://localhost:3000/v1/sql \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $HAVN_TOKEN" \
  -d '{"sql": "SELECT * FROM gold.orders LIMIT 10"}'
```

A statement that finishes within 10 seconds returns its rows:

```json
{
  "statement_id": "5fce41e1-c895-424c-ac22-d77849e7f0a3",
  "status": "succeeded",
  "row_count": 2,
  "columns": ["order_id", "customer_id", "total"],
  "error": null,
  "created_at": 1798212205.01,
  "finished_at": 1798212205.12,
  "rows": [[1, 42, 9.99], [2, 17, 19.99]]
}
```

A slower one returns `202` with the id, and keeps running:

```json
{"statement_id": "c7f0...", "status": "running"}
```

Set `"wait_seconds"` (0 to 120) to wait for a shorter or longer time.

A statement that fails also returns `200`. Check `status`: it is `pending`, `running`, `succeeded`, `failed` or `cancelled`, and `error` holds the message.

## Endpoints

| Endpoint | Permission | Purpose |
|----------|------------|---------|
| `POST /v1/sql` | execute | Run a statement |
| `GET /v1/sql/{statement_id}` | read | Status, without the rows |
| `GET /v1/sql/{statement_id}/result` | read | The result. `409` until the statement has succeeded |
| `DELETE /v1/sql/{statement_id}` | execute | Ask to cancel it. A query that is already running still runs to its end |

The `Accept` header chooses the format of `/result`:

| Accept | Body | Rows |
|--------|------|------|
| `application/json` (default) | Same as above | First 10,000 |
| `application/x-ndjson` | One JSON object per line | First 10,000 |
| `application/vnd.apache.arrow.stream` | Arrow IPC stream | All |

`row_count` is always the full number, so compare it with the rows you got. Use Arrow for large results.

## Who May See What

Sign-in works as for the rest of the API; see [Authentication](auth.md). You see the statements you ran yourself, and an admin sees all of them. Masking and row policies apply to the user who runs the statement.

The statement runs on the server's own connection and may write: `CREATE`, `INSERT` and `DROP` work for a user with execute permission. They return a single column, `Count` or `Success`. Use `/api/query` for a read-only query.

## Limits

- Results are kept in memory for one hour, and are gone when the server restarts.
- A statement has no time limit, and `DELETE` does not stop one that has started.
- At most 8 statements run at the same time by default, and the rest wait. The number is `max_concurrent` of the `query` category in [Resources](resources.md).

## Related Pages

- [Power BI, Tableau and Excel](bi-tools.md): the PostgreSQL endpoint and the OData feed
- [Arrow Flight SQL](flight-sql.md): Arrow over gRPC
- [API Reference](api-reference.md): every other endpoint
