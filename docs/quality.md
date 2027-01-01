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
| `judged(key, column)` | Somebody has judged every row. See [Rows People Go Through](#rows-people-go-through) |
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

### Rows People Go Through

Some models list rows that may be wrong and need a person to say so: a bill that looks like it was entered twice, a customer with two accounts. Give such a model a `judged` check:

```sql
@config materialized=table, schema=gold
@description Customers that may be the same one twice
@assert unique(pair_id)
@assert judged(pair_id, name, other_name), severity=warn

SELECT pair_id, name, other_name, city FROM silver.customer_pairs
```

The first column names the row and has to be the same after every build. The others are what the judgement is made on: when one of them changes, the row is open again.

The rows are gone through on "To go through" under Quality, and in the simple view on the page that the front page links to. Each one gets "It is fine" with a reason or "Needs fixing", and the check counts those that have neither. Everything that was said is kept in `_havn.judgements`, also what was taken back.

A row that needs fixing is listed under "To be fixed" until it is gone from the model. If it is still there in a build more than seven days later, the check counts it again.

Two columns are optional. Rows with the same `case_id` are shown as one, with one answer for all of them. `case_amount` is how much money the case is about, the same on each of its rows.

What holds for every row of a kind is a rule. "Say it of every row like it" writes one to `rules.yml` in the project, where it can be changed by hand and followed in Git:

```yaml
- model: gold.odd_postings
  when: kind = 'cost_missing' AND about = '5000 Wages' AND MONTH(day) = 6
  reason: Holiday pay is paid instead of wages in June
  by: kari
  since: '2026-12-31'
```

`when` is one SQL condition on the columns of the model. A rule that cannot be read, or names a column that is not there, fails the check with the reason and does not stop the build. Judgements and rules go by the name of the model, so a model that gets a new name starts with every row open.

#### Having the Language Model Look First

With the [simple view](simple-view.md) turned on, the list has a button that lets the language model look into the rows that wait. It looks things up in the tables the list is made from, with the rights of whoever asked, and answers for each row:

- **Looks fine**, and what in the data explains it. "Accept all" judges these rows as fine, each with its text as the reason.
- **Check this**, and what is odd about it. This is also the answer when it is not sure.

Every number, date and name in a text has to be in the row or in the result it was written from, and a second model reads it. A text that does not pass is left out. The model decides nothing: the check counts the row until a person has judged it. The texts are in `_havn.row_advice`, and one is dropped when what the row is judged on changes.

With "after every scheduled load" ticked it looks into new rows when a scheduled job has gone well, with the rights of whoever ticked it. No model is called when there are none, and `ai.wizard.monthly_token_cap` holds here too. It takes 40 rows at a time, the newest first.

It needs `ai.wizard.share_results`, and the column that names the row has to be one [the model may see](simple-view.md#who-sees-a-hidden-column).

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

## Tidying Up Models

**Tidy up** under **Build** lists models that could be one, and models nobody reads. The Tables page has a button for it too. It takes write access.

Models are in the same group when they have the same key, made of the same raw columns, and have rows in common. The key is the one a model states, with `@grain` for instance. For a model that states none, havn looks for a column with a different value in every row. The page names the models where there is none; write `@grain` in them to have them compared. For each group the page says how the rows go together, who reads each model, and which conditions only some of them have.

**Suggest a merge** has the language model write one model in place of the group, and point what reads the old ones at the new one: other models and saved answers. havn then builds all of it both ways in a scratch copy and compares every row. A suggestion that gives other rows goes back to the language model, three times at most, and is never shown as ready. Tests and contracts run too. You see what will happen and every changed file, and nothing is written until you press **Merge**.

- **A condition only some of the models have** stays with those that have it. You can say that it holds for all of them, or for none. Numbers can then change, and the page says which models get other rows before you approve. What you decided can be added to "Our rules", so that new answers follow it.
- **A model that something outside the models reads by name**, such as an export, a contract or a dashboard with SQL of its own, stays as a view on the new model.
- **Undo** puts the files, the answers and the tables back, until you close the merge or somebody edits one of the files. After that, use Git.
- **Keep them apart** takes the group off the list. It comes back when another model joins it.
- **Models nobody reads** are those no model, answer, dashboard or file in the project names. havn cannot see a spreadsheet or a BI tool that reads the table directly, so check before you delete one.

Models with row policies, masking or columns hidden from the language model are not merged. Move those rules by hand first. The language model gets the SQL and the columns of the models, and no rows.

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
