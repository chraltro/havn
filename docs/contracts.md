# Data Contracts

A contract is a promise about a table, written in YAML: which columns it has, and rules its data must follow. Contracts live outside the SQL, so the people who depend on a table can agree on them without editing the model. For rules that belong to one model, `@assert` lines in the SQL are simpler; the two are [compared below](#contracts-or-assertions).

## Contract Format

Contracts are `.yml` files in `contracts/`:

```yaml
# contracts/orders.yml
contracts:
  - name: orders_not_empty
    description: "Orders table must have data"
    model: gold.orders
    severity: error
    assertions:
      - row_count > 0
      - no_nulls(order_id)
      - unique(order_id)
      - accepted_values(status, ['pending', 'shipped', 'delivered'])
      - "total_amount >= 0"

  - name: customers_fresh
    description: "Customers must be loaded within 24h"
    model: silver.customers
    severity: warn
    assertions:
      - row_count > 0
```

One file can hold many contracts.

## Contract Properties

| Property | Type | Required | Default | Description |
|----------|------|----------|---------|-------------|
| `name` | string | yes | file stem | Unique contract identifier |
| `model` | string | yes | | Target model as `schema.table` |
| `description` | string | no | `""` | Human-readable description |
| `severity` | string | no | `error` | `error` or `warn` |
| `assertions` | list | no | `[]` | List of assertion expressions |
| `columns` | list | no | | Declared column shape, see [Column contracts](#column-contracts) |
| `strict` | bool | no | `false` | An undeclared column is an error |
| `on_widen` | string | no | `warn` | `warn`, `error` or `ignore` for a widening type change |
| `notify` | list | no | `[]` | `[log]` writes a line to the server log when the contract fails at `error` severity |
| `escalate_after` | integer | no | `0` | A `warn` contract becomes `error` after this many consecutive failures; `0` never escalates |

## Column contracts

Assertions are about the rows. A `columns:` block is about the columns, and it
is checked before the build,
against the schema the bind pass infers, on a warehouse where the table may not
exist yet.

```yaml
# contracts/orders.yml
contracts:
  - name: orders_shape
    model: gold.orders
    strict: true          # an undeclared column is an error
    on_widen: warn        # warn (default) | error | ignore
    columns:
      - name: order_id
        type: BIGINT
        nullable: false
        description: "Surrogate key, one row per order"
      - name: status
        type: VARCHAR
      - name: total_amount
        type: DECIMAL(38,2)
    assertions:
      - row_count > 0
```

| Column property | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | Must be a plain identifier: letters, digits, underscores, not starting with a digit |
| `type` | string | yes | Any DuckDB type name, including nested ones like `STRUCT(a INTEGER)` or `VARCHAR[]` |
| `nullable` | bool | no | `false` asserts the column does not admit nulls. Omitted means the contract says nothing about nulls |
| `description` | string | no | Documentation for the column |

Type names are checked by DuckDB itself when the contract loads, so a typo is
reported where you wrote it.

A mistake in a declaration (an unknown type, a name that is not an identifier, a
duplicate column) does not stop the rest of the contract. It is reported in `havn contracts`,
`havn validate` and `GET /api/contracts`. A contract file that cannot be read at all counts as a contract that failed.

### What each difference costs

| Difference | Severity | Why |
|---|---|---|
| Declared column is missing | error | Every consumer of that column breaks. |
| Undeclared column exists, `strict: true` | error | You asked for the shape to be exact. |
| Undeclared column exists, `strict: false` (default) | info | Declaring three columns of twenty is a normal way to use this. Reported in the contract result, not in `havn validate`. |
| Type widened (`INTEGER` to `BIGINT`, `DOUBLE` to `DECIMAL(38,1)`) | warning, or whatever `on_widen` says | Nothing downstream breaks, but you should know. |
| Type narrowed (`BIGINT` to `SMALLINT`) | error | Values are being lost. |
| Type changed category (`BIGINT` to `VARCHAR`, `VARCHAR` to `VARCHAR[]`) | error | Every expression over that column changes meaning. |
| `nullable: false` and the column admits nulls | error | The promise is broken. |

A change of parameters within one type, such as `DECIMAL(10,2)` to
`DECIMAL(38,2)`, does not count as a difference.

`DECIMAL(38,1)` against a declared `DOUBLE` is treated as a **widening**, so it
only warns. This is the most common case: `SUM(some_double)` resolves to `DECIMAL(38,1)` in DuckDB, so a contract
written by reading the model's SQL says `DOUBLE` and the real column is a
`DECIMAL`. Set `on_widen: error` on a contract where you want that to fail.

### Nullability is often unavailable

`nullable: false` is only checked when DuckDB actually distinguishes nullable
from not-null for that object. A table built with `CREATE TABLE AS`, as every
havn model is, reports **every** column as nullable through `DESCRIBE`,
whether or not a null has ever been in it. Taking that at face value would fail
every `nullable: false` declaration in every project, so an all-nullable answer
is treated as no answer and the check is skipped.

So on a normal model `nullable:` is documentation. To check the rows, use `no_nulls(column)` in `assertions:`.

### When the check runs

| Moment | Source of the real schema |
|---|---|
| `havn validate` (with the bind pass on, the default) | The bind pass, which resolves the model's SQL without building it |
| The pre-build gate in `havn serve` pipelines | The same bind pass, before the first transform runs |
| A model the bind pass did not cover | The schema recorded in `_havn.model_columns` at its last build |
| `havn contracts`, `havn check`, `POST /api/contracts/run` | A live `DESCRIBE` of the built table |

### Schema drift without a contract

The same comparison runs without a contract, using the schema recorded at a
model's last build as the baseline:

```
warning  gold.orders  output schema of gold.orders changes: added region;
                      removed legacy_id; retyped amount INTEGER -> BIGINT
```

It is off by default. Turn it on for the project:

```yaml
# project.yml
validation:
  schema_drift: warn      # warn | off
```

or per run:

```bash
havn validate --schema-drift
```

## Assertion Types

The expressions are the same as in `@assert` lines:

| Assertion | Passes when |
|-----------|-------------|
| `row_count > 0` | The table has more rows than that. Any comparison and number |
| `unique(order_id)` | No value appears twice |
| `no_nulls(customer_id)` | Every row has a value |
| `accepted_values(status, ['pending', 'shipped'])` | Every value is in the list |
| `total_amount >= 0` | The expression is true for every row |
| `AVG(amount) > 0` | The expression with an aggregate is true for the table |
| `row_count > {previous * 0.9}` | The table has at least 90% of the rows it had at the last run |
| `freshness < 24h` | The model was built in the last 24 hours |

`{previous}` accepts `* N`, `/ N`, `+ N` and `- N`. The units for freshness are `s`, `m` (minutes), `h` and `d`. Put quotes around an expression that contains a colon, or that starts with a quote or a brace.

A freshness assertion is skipped when the contract is checked against a scratch build, such as the verification of a change set.

## Severity Levels

`severity` is `error` (the default, "must pass" in the web UI) or `warn` ("warning"). It is shown with the result, on the Home page and in the history, and `notify` only reacts to `error`. With `escalate_after: 3`, a `warn` contract counts as `error` from the third failure in a row.

`havn contracts` and `havn check` exit with 1 when a contract with `severity: error` fails. One with `severity: warn` is printed as a warning and does not stop a script or a CI run, unless it has become `error` through `escalate_after`.

## Running Contracts

```bash
havn contracts                     # all of them
havn contracts orders_not_empty    # by contract name
havn contracts gold.orders         # by model
havn contracts --history           # earlier results, newest first
```

```
Running 3 contract(s)...

  PASS  orders_not_empty (gold.orders) [12ms]
         pass  row_count > 0
         pass  no_nulls(order_id)
         pass  unique(order_id)
  PASS  revenue_check (gold.daily_revenue) [5ms]
         pass  row_count > 0
  FAIL  regions_have_data (gold.region_risk) [3ms]
         pass  row_count > 0
         FAIL  no_nulls(region) (1 nulls out of 237 rows (0.4%))

1 contract(s) failed, 2 passed.
```

The contracts run against the active environment. To check another one, use `havn check --env prod`, which also validates the models and runs their assertions and [unit tests](unit-tests.md).

### In the Web UI

Open **Quality** under **Observe** and choose **Contracts**. **Run contracts** runs them all. Click a contract to see every rule with its result, and **Show run history** to see earlier runs. **Check** in the **Run** menu runs the contracts together with validation and assertions.

## Contract History

Every contract evaluation is recorded in `_havn.contract_results`:

| Column | Type | Description |
|--------|------|-------------|
| `id` | VARCHAR | Unique result ID |
| `contract_name` | VARCHAR | Contract identifier |
| `model` | VARCHAR | Target model |
| `passed` | BOOLEAN | Whether all assertions passed |
| `severity` | VARCHAR | `error` or `warn` |
| `detail` | JSON | Per-assertion results |
| `consecutive_failures` | INTEGER | Failures in a row up to and including this one; drives `escalate_after` |
| `checked_at` | TIMESTAMP | Evaluation timestamp |

## API

| Endpoint | Purpose |
|----------|---------|
| `GET /api/contracts` | All contracts with their models, rules and columns |
| `POST /api/contracts/run` | Run them |
| `GET /api/contracts/history` | Earlier results |
| `GET /api/contracts/{model_name}/history` | Earlier results for one model |

A run returns:

```json
{
  "total": 3,
  "passed": 2,
  "failed": 1,
  "results": [
    {
      "contract_name": "orders_not_empty",
      "model": "gold.orders",
      "passed": true,
      "severity": "error",
      "duration_ms": 12,
      "error": null,
      "assertions": [
        {"expression": "row_count > 0", "passed": true, "detail": "1234"}
      ]
    }
  ]
}
```

## Contracts or Assertions

| | `@assert` in the model | Contract |
|---|---|---|
| Written in | The SQL file | A YAML file in `contracts/` |
| Checked | After every build of the model | Columns before the build, in `havn validate`. Rows when you run `havn contracts` or `havn check` |
| Can declare columns | No | Yes |
| History | `_havn.assertion_results` | `_havn.contract_results` |

A good start is `row_count > 0` and a unique key without nulls for every table others depend on. Group contracts by subject, for example `contracts/finance.yml`, and run `havn check` in CI.

## Related Pages

- [Quality](quality.md): freshness, profiles, anomalies
- [Transforms](transforms.md): `@assert` in SQL models
- [Unit Tests](unit-tests.md): check a model on rows you write yourself
- [Sentinel](sentinel.md): notice when a source changes its columns
