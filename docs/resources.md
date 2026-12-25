# Resource Manager

havn sorts heavy work into four categories. Each has a limit on how many tasks run at once, so a long build cannot keep every query waiting, and ten queries cannot start on top of each other.

## Categories

| Category | Covers | Memory | Threads | At once |
|----------|--------|--------|---------|---------|
| `transform` | Building models | 4 GB | 4 | 2 |
| `query` | Queries, dashboards, reports, notebooks, the [SQL API](sql-api.md) and [Flight](flight-sql.md) | 2 GB | 2 | 8 |
| `streaming` | Ingest scripts, webhook batches, changes from Postgres | 1 GB | 2 | 4 |
| `system` | Export scripts, DuckLake maintenance, export to a DuckDB file | 1 GB | 2 | 2 |

The numbers are the defaults. When a category is full, new tasks wait for a free place.

Only **At once** is a firm limit. Memory and threads are set on DuckDB when a task starts, and DuckDB has one such setting for the whole process, so the task that started last decides for everything that is running. When DuckDB reaches the memory limit it writes to disk where it can.

## Changing the Limits

In project.yml. Leave out the categories you do not want to change:

```yaml
resources:
  transform:
    memory_gb: 16
    threads: 8
    max_concurrent: 2
```

Or on a running server, which also saves it in project.yml:

```bash
curl -X PUT http://localhost:3000/api/resources/allocation \
  -H "Content-Type: application/json" \
  -d '{"category": "transform", "memory_gb": 16, "threads": 8, "max_concurrent": 2}'
```

The **Settings** page has a memory limit and a thread count of its own under **Resources**. Those are the `database:` settings that every connection starts with; see [Configuration](configuration.md).

## Seeing and Cancelling Tasks

| Endpoint | Permission | Purpose |
|----------|------------|---------|
| `GET /api/resources` | read | Limits, running tasks and the last 20 finished ones |
| `GET /api/resources/stream` | read | The same as server-sent events, every 2 seconds |
| `POST /api/resources/cancel/{task_id}` | execute | Cancel a running task |
| `PUT /api/resources/allocation` | write | Change the limits of a category |

Cancelling interrupts the statement in DuckDB. It works for model builds. Queries, notebooks, scripts and statements from the SQL API are listed too, but cancelling them does not stop them yet.

## Related Pages

- [Performance](performance.md): slow models and what to do about them
- [Telemetry](telemetry.md): the same numbers in Prometheus
