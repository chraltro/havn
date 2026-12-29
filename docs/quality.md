# Data Quality

havn has four kinds of checks on data:

- **Assertions** are rules inside a model, checked every time the model is built.
- **Contracts** are rules and column lists in YAML files. See [Contracts](contracts.md).
- **Freshness** tells how long ago a model was built.
- **Profiles and anomalies** record row counts, nulls and distinct values, and point out unusual changes.

Two more check the SQL itself, without looking at the data: the [bind pass](#validation-and-type-resolution) below, and [unit tests](unit-tests.md) on rows you write yourself.

In the web UI, all of this is on the **Quality** page under **Observe**, with one view each for Freshness, Profiles, Assertions, Contracts and Anomalies. The first view, **All checks**, lists every check of every kind, unit tests and [schema drift](sentinel.md) too: where it is written, when it is checked, and how it went the last time. **Check** in the **Run** menu runs validation, assertions and contracts at once.

## Assertions

Write `@assert` lines at the top of the model:

```sql
@config materialized=table, schema=gold
@assert row_count > 0
@assert unique(customer_id)
@assert no_nulls(customer_id)
@assert no_nulls(email), severity=warn
@assert accepted_values(status, ['active', 'inactive', 'suspended'])
@assert lifetime_value >= 0

SELECT
    customer_id,
    email,
    status,
    SUM(order_total) AS lifetime_value
FROM silver.customers
GROUP BY 1, 2, 3
```

| Assertion | Passes when |
|-----------|-------------|
| `row_count > 100` | The table has more than 100 rows. `>=`, `<`, `<=`, `=` and `!=` work too |
| `unique(column)` | No value appears twice |
| `no_nulls(column)` | Every row has a value |
| `accepted_values(column, [...])` | Every value is in the list |
| Any SQL condition, such as `amount >= 0` | It is true for every row |
| A condition with an aggregate, such as `AVG(amount) > 0` | It is true for the table |

`@grain` and `@source_freshness` are two related directives; see [Transforms](transforms.md).

### What Happens When One Fails

- The table has been built by then, and stays. It is not rolled back.
- The model gets the status `assertion_failed`, and the models downstream of it are not built.
- With `severity=warn` the failure is only reported, and the build goes on.
- All assertions of a model are checked, also after the first failure.

The result says how much is wrong: the number of duplicates, the nulls as a count and a percentage, a sample of the unexpected values, or how many rows break the rule.

```bash
havn assertions                                                    # latest results
curl http://localhost:3000/api/assertions                          # the same, as JSON
curl http://localhost:3000/api/assertions/gold.customer_summary    # one model
```

Results are stored in `_havn.assertion_results`.

## Profiles

After building a model as a table, `incremental` or `snapshot`, havn counts its rows and columns, and for each column the share of nulls and the number of distinct values. Views are not profiled.

```bash
havn profile                            # every model
havn profile gold.earthquake_summary    # one model, column by column
```

```
gold.region_risk  (237 rows, 10 columns)
  Profiled at: 2026-01-15 06:00:12

  Column          Null %   Distinct   Status
  region            0.4%        236   has nulls
  total_events      0.0%         29   ok
  avg_magnitude     0.0%        122   ok
```

The same as JSON: `GET /api/profiles` and `GET /api/profiles/{model_name}`.

For a closer look at any table, open it under **Tables**, or call `GET /api/tables/{schema}/{table}/profile`. That also gives the lowest, highest and average values.

## Anomalies

After every build, havn compares the new numbers of each model with those of its last 30 builds. It looks at the row count, the average share of nulls, the average number of distinct values, and the sum of each number column. Where the sum is as usual, it looks at the average of the column too. A value more than 2 standard deviations from the mean is reported as an anomaly: in the output of the run, in the **Anomalies** view, and as an [alert](#alerts) if you have set up a channel.

havn also looks at each column by itself. A column that is empty in every row and had values in the build before is reported from the second build on, and one that is empty in far more rows than ever (10 percentage points) from the fourth. This is how a join shows that it no longer finds its rows: a stray blank at the end of an order number gives no error, only a column without values. The [simple view](simple-view.md) says so on every answer built on the table, for 30 days or until a build has the values again. A check on such a column, `ABS(difference) < 0.005`, holds because there is nothing left to test, so it is a warning and not a pass. havn does not change the key: that belongs in your SQL.

Number columns that nobody adds up are not summed: the key of the model (`@grain`, `unique_key` or `@assert unique(...)`), and columns whose name ends as a key, a code or a part of a date does, such as `customer_id`, `postcode` and `year`. **What is watched** in the **Anomalies** view lists the columns of each model, both kinds.

Nothing else is reported before the fourth build of a model. Sums and averages count from the first build with a havn that keeps them. A number that has been the same in every build is reported when it changes by more than a tenth, and so is a sum that hardly moves.

Where a mask or a row policy applies to a table, the output of the run and the alert say which number is unusual, but not what it is.

```bash
curl http://localhost:3000/api/anomalies
curl http://localhost:3000/api/anomalies/gold.customer_summary
```

Change this in `project.yml`:

```yaml
quality:
  anomaly_detection:
    enabled: true
    lookback: 30        # builds to compare with
    threshold: 2.0      # standard deviations from the mean
    notify: [slack]     # channels, instead of those under alerts
```

## Freshness

```bash
havn freshness                  # every model; stale after 24 hours
havn freshness --hours 6        # another limit
havn freshness --hours 24 --alert
havn freshness --sources        # also the sources named in @source_freshness lines
```

`--alert` sends one alert that lists the stale models. `--source-min-rows N` also marks a model as stale when one of its sources has fewer than N rows. The API is `GET /api/freshness?max_hours=24`.

For the age of the data in tables from outside, see [Sources](sources.md#freshness).

## Validation and type resolution

`havn validate` runs a **bind pass** over your models: every model's SQL is
handed to DuckDB's binder in an empty in-memory database, which resolves names
and types without reading any rows.

```bash
havn validate              # bind pass on, once a warehouse exists
havn validate --no-bind    # structure and DAG checks only
havn validate --bind       # ask for it explicitly
```

The pass creates each model as a view in dependency order inside the shadow
catalog, using the SQL in your file. Nothing is written to the warehouse, and
nothing is built. This means:

- A model that has never run still resolves,
  because the shadow has its definition, so a bad column on an unbuilt upstream
  is caught.
- If the built table has an old shape, the definition in the file is used.
- Your macros and any loaded extensions are known inside the shadow, so they
  are not reported as unknown functions.

### How the shadow is isolated

The shadow is a private `:memory:` DuckDB database of its own, opened for the
call and closed at the end of it. It is never attached to the warehouse, and
no model SQL ever runs against a warehouse connection. The base objects your
models read (landing tables, seeds, sources, models outside the bound chain)
are recreated in it as **empty** tables with the real column types, read from
`information_schema`; an empty table binds exactly like a populated one, so no
warehouse row is ever copied in. The warehouse connection is only a catalog
source, and a read-only one is enough.

Before a single line of model SQL runs, the shadow loads its extensions,
registers your macros, and then turns `enable_external_access` off and locks
its configuration. From that point `read_csv`, `read_text`, `glob`, a bare
`FROM '<path>'`, `COPY ... TO`, `ATTACH`, `INSTALL`/`LOAD` and any attempt to
re-enable the switch all fail inside the shadow. That matters because
`POST /api/bind` takes an unsaved buffer from anyone with **read** permission:
the buffer is validated as a read-only single statement first, by the same
check `/api/query` uses, and is never bound at all if it fails. So a bind
request cannot write to the warehouse, cannot read or write a server file, and
cannot be a way to run SQL.

The cost is that a model which legitimately reads a file, such as
`read_parquet('data/x.parquet')`, cannot be bound. Those are reported as a
warning that names the model, and the model and everything downstream of it are
skipped.

Findings are reported as **bind errors**, with a line number:

```
  error gold.summary:4: bind error: Referenced column "no_such_column" not found in FROM clause!
```

### What the bind pass catches

| Problem | Example |
|---|---|
| Wrong number of arguments | `date_trunc(event_ts)` |
| Unknown function | `no_such_fn(x)` |
| Operator overload failure | `customer + 1` where `customer` is `VARCHAR` |
| Missing column | `SELECT no_such_column FROM silver.orders` |
| Missing column on an upstream that was never built | same, with `silver.orders` unbuilt |
| Missing struct key | `payload.zzz` where `payload` is `STRUCT(a INTEGER)` |
| Ambiguous reference | `SELECT customer FROM a, b` with `customer` in both |
| Aggregation without GROUP BY | `SELECT customer, SUM(amount) FROM ...` |
| Set-operation arity mismatch | `SELECT a UNION ALL SELECT a, b` |

It also gives you the model's inferred output columns and their types, which
is what the editor's hover and the `/api/bind` endpoint return.

### What it does not catch

The binder knows the types and never sees the values. A conversion that fails
on the data passes the check and fails when the model is built:

```sql
-- binds fine, returns INTEGER; fails on the first row that is not a number
SELECT CAST(customer AS INTEGER) AS id FROM landing.orders
```

The same applies when you compare a number with a text constant, or join on
columns whose types can be converted but whose values cannot.

### Where the bind pass runs

- `havn validate`, as above.
- The pre-build gate in the web UI. A pipeline that would build a model with a
  bind error stops before building anything. When the run also includes ingest
  steps, the gate runs after ingest and before the first transform, so the
  landing tables it needs are already there.
- `POST /api/bind`, which the editor calls on a debounce for live markers.
  Read permission, and the buffer goes through the read-only validator first;
  a rejected buffer comes back as HTTP 200 with `"ok": false` and one error
  carrying the reason.
- The `bind_model` MCP tool, for agents editing SQL. SQL supplied to the tool
  goes through the same validator; binding a model by name does not, because
  that is the project's own file.

`havn validate --bind` skips the read-only validator: that is a local, trusted
user binding files they wrote, which may legitimately read a parquet file. It
still gets the isolated, locked-down shadow.

## Running Every Check

```bash
havn check                                      # everything
havn check gold.customer_summary silver.orders  # some models
havn check --env test                           # another environment
```

`havn check` validates the models, runs their assertions on the tables as they are now, runs the contracts, and runs the unit tests (skip those with `--no-unit-tests`). It exits with 1 if anything fails, so it can serve as a step in CI.

## Alerts

havn can send a message to Slack, to a webhook of your own, by e-mail, or to its log:

```yaml
# project.yml
alerts:
  channels: [slack, email]        # slack, webhook, email, log
  slack_webhook_url: ${SLACK_WEBHOOK_URL}
  webhook_url: https://alerts.example.com/havn
  email_to: [data@example.com]    # through the mail server under reports.smtp
  on_success: false
  on_failure: true
  on_assertion_failure: true
```

Leave out `channels` to use every address you have set. havn sends an alert when:

- a job, a stream or `havn transform` ends, with failure or success as set above. Failed assertions count as failure
- an assertion rejects a model in one of those runs, one alert for each model (`on_assertion_failure`, on unless you turn it off). An assertion with severity `warn` sends nothing, and neither does a build for a pull request, a branch or a deploy
- a scheduled run has not started within a chosen time; see [Scheduler](scheduler.md#runs-that-did-not-start)
- an anomaly is found
- a stale model is found by `havn freshness --alert`
- a build is much slower than before, or a live model has trouble; see [Performance](performance.md) and [Live Models](live-models.md)

`on_stale` is accepted, but has no effect.

Send a test message from **Alerts** in the settings, or with the API:

```bash
curl -X POST http://localhost:3000/api/alerts/test \
  -H "Content-Type: application/json" \
  -d '{"channel": "slack", "slack_webhook_url": "https://hooks.slack.com/..."}'
```

`GET /api/alerts` lists what has been sent.

## Related Pages

- [Contracts](contracts.md): rules and column lists in YAML
- [Unit Tests](unit-tests.md): check a model on rows you write yourself
- [Transforms](transforms.md): every directive a model can have
- [Sentinel](sentinel.md): notice when a source changes its columns
- [Performance](performance.md): slow models and slow queries
