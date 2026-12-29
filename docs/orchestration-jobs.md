# Orchestration Jobs

A job is a YAML file in `orchestration/` that says what to run and, optionally, when. A job names targets (models, ingest scripts, export scripts) and havn works out the order. A job can have several schedules, tags and retries, and the web UI has an editor for it.

`streams:` in `project.yml` is the older way to define a pipeline and still works. See [Pipelines](pipelines.md) for streams and [From Streams to Jobs](streams-to-jobs.md) for converting one.

## Creating a Job

Each `.yml` file in `orchestration/` is one job:

```yaml
# orchestration/daily-refresh.yml
name: daily-refresh
description: "Full daily pipeline"
targets:
  - gold.*
  - export/daily_report.py
schedules:
  - "0 6 * * *"
  - "0 18 * * *"
tags:
  - production
  - daily
retry: 2
retry_delay: 30
```

Only `targets` is required.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | file name without `.yml` | Name of the job |
| `description` | string | `""` | Shown in the job list |
| `targets` | list | required | What to run, see [Targets](#targets) |
| `exclude` | list | `[]` | Subtracted from the selection, same grammar |
| `resolve` | string | `upstream` | `upstream` or `none`, see [resolve](#resolve) |
| `full_refresh` | bool | `true` | `false` skips unchanged models, see [full_refresh](#full_refresh) |
| `unit_tests` | bool | `true` | Run the models' [unit tests](unit-tests.md#before-a-build) first. A model with a failing test is not built and the job fails. They are step 0 of the run, with each test by name |
| `schedules` | list | `[]` | Cron expressions, intervals or `after <job>`, see [Schedules](#schedules) |
| `timezone` | string | `scheduler.timezone` | Time zone of the cron expressions |
| `overlap` | string | `scheduler.overlap` | `skip` or `queue` when the last run is still going |
| `catchup` | bool | `scheduler.catchup` | Run fires that were missed while the scheduler was down |
| `tags` | list | `[]` | Labels to filter on in the UI |
| `retry` | int | see below | Attempts after the first for each step that fails |
| `retry_delay` | int | `10` | Seconds between attempts |
| `timeout_minutes` | int | `60` | The job is stopped after this long |
| `enabled` | bool | `true` | `false` pauses the schedules |
| `notify` | list | `[]` | Who is told when the job ends: `slack`, `webhook`, `log` or `none`. Empty is the channels in [`alerts:`](configuration.md#alerts) |

Without `retry`, a load that fails in a scheduled run is tried twice more, a minute apart, so that a source that is away for a moment does not leave old numbers in the morning. Models and exports, and jobs that you start yourself, are not tried again. `retry: 0` turns it off.

[Scheduler](scheduler.md) explains `timezone`, `overlap` and `catchup`. The older single-value keys `target:` and `cron:` are still read. Files that havn writes itself, for scheduled meeting reports in the [simple view](simple-view.md), also have an `after:` list.

A file that cannot be read as a job is left out of the list. `havn jobs` and `havn validate` say which one and why.

## Targets

`targets:` takes the selector grammar documented under [Selecting models](transforms.md#selecting-models): wildcards, `+x`, `x+`, `@x`, `2+x`, `tag:`, `path:`, `package:`, `config.<key>:` and `state:modified`. Scripts are targets too:

| Target | Runs |
|---|---|
| `gold.revenue` | the model and everything it depends on (with the default `resolve`) |
| `silver.*` | every model in `silver`, and what they depend on |
| `silver.orders+` | the model and every model downstream of it |
| `ingest/orders.py` | that ingest script |
| `ingest/orders.py+` | that script, then every model downstream of the tables it creates |
| `export/report.py` | that export script, after the models it reads and their upstream |

When a model in the plan reads a source table, the ingest scripts that mention that table are added in front. Exports are never added for you: list each one. Wildcards work for models only, so `ingest/*` and `export/*` match no script.

Everything runs in one order: ingest scripts, then models by dependency, then exports.

### Exclude

```yaml
name: nightly
targets:
  - tag:daily
exclude:
  - tag:expensive
  - gold.experimental_*
```

### resolve

| Value | Meaning |
|---|---|
| `upstream` (default) | A target with no `+` markers means `+target`: its upstream is pulled in. A downstream expansion also pulls in the upstream of everything it reached, so the plan can be built from scratch. |
| `none` | Targets run literally. `gold.orders` is `gold.orders` and nothing else, and no ingest script is added. |

With `resolve: none` the selectors say exactly what runs. `havn jobs preview <name>` prints the plan in either mode.

### full_refresh

By default a job rebuilds every model in its plan, changed or not, so models that read sources change detection cannot see (`read_csv`, external tables) stay fresh. Assertions run either way, and a failed one blocks everything downstream.

```yaml
name: incremental
targets:
  - gold.*
full_refresh: false   # skip models whose SQL and upstream are unchanged
```

With `full_refresh: false` the job builds the way `havn transform` does. `havn jobs run <name> --force` rebuilds everything regardless.

## Schedules

`schedules` takes three formats, and a job fires whenever any of its schedules matches. The scheduler must be running: `havn schedule start`, or `havn serve --schedule`.

**Cron**, with five fields: minute, hour, day of month, month, day of week.

```yaml
schedules:
  - "0 6 * * *"       # 6 AM daily
  - "0 9 * * 1"       # 9 AM every Monday
  - "*/30 * * * *"    # every 30 minutes
  - "0 6,18 * * *"    # 6 AM and 6 PM
```

**Intervals**, for periods cron cannot express:

```yaml
schedules:
  - "every 30 minutes"
  - "every 2 weeks"
  - "every 1 month"
```

The units are `minute`, `hour`, `day`, `week`, `month` (30 days) and `year` (365 days), singular or plural.

**After another job**, by its name:

```yaml
schedules:
  - "after nightly-load"
```

The job starts when the other one has succeeded, whether the scheduler, a person or `havn jobs run` started it. A run that failed starts nothing, and several runs in quick succession start it once. Jobs that would start each other are refused. To start work when new rows arrive, use a [live model](live-models.md) instead.

In the web UI, choose the job under **+ After another job** in the form.

A job without `schedules` runs only when you start it. A job that is saved after a time has passed waits for the next one.

## Commands

```bash
havn jobs                       # list jobs with status and next run
havn jobs preview <name>        # show the resolved plan without running
havn jobs run <name>            # run now
havn jobs history               # recent job runs
havn jobs history --job <name>  # runs of one job
havn jobs enable <name>
havn jobs disable <name>
```

`havn jobs run` exits with an error code when the job did not succeed, so cron and CI can tell.

A target that names nothing in the project, such as a misspelt model, makes the run fail with the name in its error. The steps that can run still do. `havn validate` finds such targets before a run does.

`havn jobs preview` resolves the targets against the current DAG. The estimates come from earlier runs, and a script that does not exist is marked `missing`:

```
full-refresh — gold.*
Steps: 9 (1 ingest, 7 transform, 1 export)
Estimated: 0.1s

    1. ING  ingest/earthquakes.dpnb
    2. TRF  bronze.earthquakes (~12ms)
    3. TRF  silver.earthquake_events (~20ms)
    ...
    9. EXP  export/earthquake_report.py
```

## Notifications

Job runs use the project's `alerts:` settings. `on_failure` covers a failed or timed-out job and `on_success` a finished one; a run that a person cancelled sends nothing. See [Quality](quality.md#alerts).

## Web UI

The **Orchestration** tab (under **Build**) has three pages.

**Plan Jobs** lists the jobs with their targets, schedules, last and next run, and the last ten runs as dots. **+ New job** opens a form in the list itself, and **Edit** and **Clone** open the same form for an existing job. Two helpers fill in the harder fields:

- The target picker draws ingest scripts, models and exports side by side. Click a box to select it. The arrow on its left adds everything upstream (`+x`), the arrow on its right everything downstream (`x+`), and the boxes that will run are highlighted.
- The schedule wizard has common schedules, intervals, another job to start after, a page for each cron field and a raw expression. It shows the next run times as you go.

**Job Results** lists recent runs, including runs started with the **Run** button in the top bar. Select a run to follow its steps live. Click a step to see its output, error or rows.

**Schedules** lists everything in the project that starts without a person: streams, jobs, reports, the nightly backup, live models and DuckLake housekeeping. Each line has when it starts, in which time zone, the next time and how the last run went. A paused job and a schedule that cannot work are in the list too, with the reason. Below the list are the tables that are not in any schedule, so that nobody builds them unless somebody does it by hand. The same list is under **Settings > Scheduler**. A dashboard that reads such a table says so under its toolbar, and so does the form for a scheduled report.

**Observe > Runs** has every run: the job or stream it was, whether a person, a schedule, the command line or another job started it, who, the exact time, and the planned time beside it for a scheduled run.

Saving a job in the UI writes the YAML file, and editing the file changes the job. No restart is needed. Run history is kept in `_havn.job_runs` in the warehouse.

## Related Pages

- [Pipelines](pipelines.md): streams, ingest scripts and error handling
- [Scheduler](scheduler.md): how schedules fire, time zones, missed runs
- [Transforms](transforms.md): SQL model reference
- [From Streams to Jobs](streams-to-jobs.md): convert a stream
