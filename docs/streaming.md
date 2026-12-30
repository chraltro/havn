# Streaming Ingestion

havn takes in events as they happen in two ways, and has the start of a third:

| Way | Start with | Use it for |
|-----|------------|------------|
| Webhook | `POST /api/ingest/webhook/{source}` | Services that can send events |
| Polling | `havn poll` | REST APIs that cannot |
| Postgres log | your own Python code | Changes in Postgres. Not ready to use: it needs a package havn does not ship |

Each fills a table in `landing`. A [live model](live-models.md) can then rebuild within seconds of new rows.

## Webhooks

```bash
curl -X POST http://localhost:3000/api/ingest/webhook/orders \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $HAVN_TOKEN" \
  -d '{"id": 42, "total": 19.99}'
# 202 {"status": "staged", "source": "orders"}
```

The event goes to `_havn.webhook_staging`, and a background worker moves the events in batches to `landing.orders` every 15 seconds ([this can be changed](#settings)). That table has `id`, `received_at` and `payload` (JSON), and `_havn_seq`, a number that grows with every batch. An event that has been moved is deleted from `_havn.webhook_staging` about an hour after it arrived; one that has not been moved stays there, and is moved after a restart of the server.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/streaming/webhook/status` | Events waiting, and what the worker has done |
| `POST /api/streaming/webhook/flush` | Move the waiting events now |

There is also an older endpoint, `POST /api/webhook/{name}`. It checks a shared secret instead of a user, and writes to `landing.<name>_inbox` right away. Use that one for a service that can send a secret header and has no havn token; see the [webhook connector](connectors.md#webhook-connector).

## Polling a REST API

Describe the API as a connection in project.yml:

```yaml
connections:
  tickets:
    type: rest_api
    url: https://api.example.com/v1/tickets
    auth_header: Bearer ${TICKETS_TOKEN}
    json_path: data.items
    watermark_field: updated_at
    watermark_param: since
    poll_interval_seconds: 300
```

```bash
havn poll once --connector tickets                 # one poll, for example from cron
havn poll start --connector tickets                # keep polling, Ctrl+C stops
havn poll start --connector tickets --background
havn poll status
havn poll stop --connector tickets
```

Rows land in `landing.tickets`. With a `watermark_field`, havn remembers the highest value it has seen and asks only for newer rows. Without one it fetches everything each time. Fetched rows are always added to the table, so remove duplicates in the bronze model.

The rows of a poll and the highest value are saved together. A poll that is interrupted saves neither, and the next one fetches the same rows again.

| Key | Default | Meaning |
|-----|---------|---------|
| `url` | required | The address to fetch |
| `method` | `GET` | HTTP method |
| `headers` | | Extra headers |
| `auth_header` | | Value of the `Authorization` header |
| `json_path` | `$` | Where the rows are in the answer, for example `data.items` |
| `timeout` | 30 | Seconds to wait for the answer |
| `watermark_field` | | The field whose highest value is remembered |
| `watermark_param` | `watermark_field` | The query parameter that carries it |
| `pagination_key` | | The field with the address of the next page. `links.next.href` for a nested one, `header:Link` for the `Link` header |
| `max_pages_per_poll` | 10 | The most pages one poll may fetch. When there are more, the poll fails and saves nothing, so no rows are skipped |
| `poll_interval_seconds` | 60 | Seconds between polls |

`GET /api/streaming/pollers` lists the pollers with their last value, and `POST /api/streaming/pollers/{connector_name}/poll-once` polls once.

## Postgres Changes From the Log

This is not a finished feature. havn has a class that reads inserts, updates and deletes from the Postgres write-ahead log and writes them to `landing`, but:

- the part that decodes the log, `pypgoutput`, is not included. Until you add it, `build_consumer` stops with a message that says so. `src/havn/vendor/pypgoutput/__init__.py` in the source has the steps
- no command, setting or part of `havn serve` starts a consumer. You start it from a Python program of your own
- it has been tested with made-up messages, not with `pypgoutput` and a real Postgres

With the package in place, a consumer is started like this:

```python
from havn.engine.streaming.cdc_logical import LogicalCDCConfig, build_consumer

config = LogicalCDCConfig(
    dsn="postgres://repl:secret@db.internal/prod",
    slot_name="havn_prod",
    publication="havn_pub",
    tables=["public.orders", "public.customers"],
)
consumer = build_consumer(config, connection_factory=open_connection)
consumer.start()
```

`open_connection` is a function that returns a DuckDB connection to the warehouse. The consumer writes every 10 seconds, or when 50 changes are waiting for a table. [Live Models](live-models.md#cdc-inserts-updates-and-deletes) shows how to turn the changes back into a table.

For most Postgres sources the [Postgres connector](connectors.md) with a [high watermark](cdc.md) is enough, and works without any of this.

## DuckLake Maintenance

On a DuckLake warehouse, `havn serve` also keeps the files in order:

- writes small inserts that DuckLake keeps in its catalog out to Parquet (every 10 minutes)
- merges small files (every 30 minutes)
- makes a checkpoint and drops snapshots older than 7 days (once a day)

A DuckDB warehouse does not need this.

## Settings

```yaml
# project.yml, with the default values
streaming:
  flush_interval: 15            # seconds between two moves of webhook events
  batch_size: 500               # events per source in one move
  maintenance:                  # DuckLake only
    flush_interval: 600         # seconds
    merge_interval: 1800
    checkpoint_interval: 86400
    snapshot_retention_days: 7
```

Restart `havn serve` after a change.

## Metrics

`havn_streaming_events_total` and `havn_rows_processed_total{category="streaming"}` on `/metrics` count the events. See [Telemetry](telemetry.md).

## Related Pages

- [Live Models](live-models.md): rebuild models from new events
- [Change Data Capture](cdc.md): fetch only what changed, on a schedule
