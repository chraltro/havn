# Observability

Where to look when you want to know how havn is doing: in the web UI, from a monitoring system, or in the logs.

## In the Web UI and the CLI

- **Home** shows the state of the project and the last runs.
- **Observe > Runs** lists what ran, how long it took and what failed. `havn history` shows the same on the command line, and `havn status` a short summary.
- **Observe > Performance** shows slow models. See [Performance](performance.md).

## Health Checks

| Endpoint | Answer |
|----------|--------|
| `GET /health` | `{"status": "ok"}` as long as the server answers. It does not open the warehouse. Use it to decide whether to restart a container. |
| `GET /api/health` | The same with `database`, which is `false` when the warehouse cannot be read, and `boot`, the time the server started. |

Neither needs a sign-in.

## Prometheus

`GET /metrics` gives numbers about queries, builds, jobs and queues to Prometheus. It is off until you set `telemetry.prometheus.enabled: true` in `project.yml` or the environment variable `HAVN_METRICS_TOKEN`. [Telemetry](telemetry.md) has the settings and the list of metrics, and describes OpenTelemetry traces and OpenLineage events as well.

## Numbers as JSON

| Endpoint | What it gives |
|----------|---------------|
| `GET /api/metrics` | Counts of models, runs and failures |
| `GET /api/metrics/models` | Numbers for each model |
| `GET /api/metrics/slow-queries` | Queries on the **Query** page that took five seconds or more |

These need read permission when sign-in is on.

## Logs

havn writes its log to standard error. Set `HAVN_LOG_FORMAT=json` to get one JSON object per line, for a system that collects logs:

```bash
HAVN_LOG_FORMAT=json havn serve
```

```json
{"ts": "2026-01-15T06:00:03.120Z", "level": "INFO", "logger": "havn.scheduler", "message": "Scheduler started"}
```

An error adds `exc_info` with the traceback. The web server's own lines about requests keep their format. The level is `INFO` and cannot be changed.

## Related Pages

- [Telemetry](telemetry.md): Prometheus, OpenTelemetry and OpenLineage
- [Resources](resources.md): limits on memory, threads and tasks
- [Quality](quality.md): alerts when a run fails
