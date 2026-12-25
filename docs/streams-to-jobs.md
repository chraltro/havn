# From Streams to Jobs

`streams:` in `project.yml` is the first way havn had to define a pipeline. It still works and is not being removed. New pipelines are better written as [jobs](orchestration-jobs.md), which take model selectors, several schedules and an editor in the web UI. This page shows how to convert a stream.

## Before and After

A stream in `project.yml`:

```yaml
streams:
  daily-etl:
    description: "Daily ETL with retries"
    schedule: "0 6 * * *"
    retries: 3
    retry_delay: 10
    steps:
      - ingest: [all]
      - transform: [all]
      - export: [all]
```

The same as a job:

```yaml
# orchestration/daily-etl.yml
name: daily-etl
description: "Daily ETL with retries"
schedules:
  - "0 6 * * *"
retry: 3
retry_delay: 10
full_refresh: false
targets:
  - "*"
  - export/daily_report.py
```

A stream lists its steps. A job names targets, and havn finds the order. `"*"` is every model. The ingest scripts that feed those models are added by themselves, and a new model is included without editing the job.

## Field Mapping

| Stream field | Job field | Notes |
|---|---|---|
| `description` | `description` | Same |
| `schedule` | `schedules` | A list |
| `retries` | `retry` | Renamed |
| `retry_delay` | `retry_delay` | Same; the default is 10 seconds instead of 5 |
| `timezone`, `overlap`, `catchup` | same names | Same |
| `transform: [all]` | `targets: ["*"]` | Or fewer models, such as `gold.*` |
| `ingest: [all]` | nothing | Scripts that feed the selected models are added. List others as `ingest/name.py` |
| `export: [all]` | `targets: [export/name.py]` | List each script; there is no wildcard for scripts |
| `seed: [all]` | nothing | A job does not load seeds. Run `havn seed` when a CSV changes |
| `webhook_url` | nothing | Use `alerts:` in `project.yml`, which covers every job and stream |

One default differs: a job rebuilds every model in its plan unless you set `full_refresh: false`. A stream skips unchanged models.

```yaml
# project.yml
alerts:
  slack_webhook_url: ${SLACK_WEBHOOK_URL}
  on_failure: true
  on_success: false
```

## Switching Over

Check what the job will run, then run it once:

```bash
havn jobs preview daily-etl
havn jobs run daily-etl
```

When it looks right, delete the stream from `project.yml`. Until then the scheduler runs both.

Streams and jobs can live side by side, and a short pipeline with one schedule is fine as a stream.

## Related Pages

- [Orchestration Jobs](orchestration-jobs.md) -- Full job reference
- [Pipelines](pipelines.md) -- Stream reference
- [Configuration](configuration.md) -- Full `project.yml` reference
