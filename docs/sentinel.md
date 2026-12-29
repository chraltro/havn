# Schema Sentinel

Source tables change without warning: a column is renamed, a type changes, a field disappears. Schema Sentinel records what every source table looks like, compares it with the last time, and tells you which models a change affects.

A source is any table your models read that no model builds, such as `landing.orders`. havn finds the sources from the models, so there is no list to maintain.

## When It Runs

`havn transform` checks the sources before it builds. If it finds a breaking change it stops, prints the change and exits with an error. The new schema is recorded at the same time, so the next `havn transform` goes ahead.

You can also run the check yourself:

```bash
havn sentinel check                            # every source
havn sentinel check --source landing.orders    # one source
havn sentinel diffs                            # recent changes
havn sentinel impacts --diff 3f2a              # what one change affects (an id prefix is enough)
havn sentinel history --source landing.orders  # recorded schemas of one source
```

Jobs, streams and the **Run** button in the web UI do not run the check. To have one in CI, call `havn sentinel check` and read its output: it exits with 0 when it finds a change too.

The first check of a source only records its schema. There is nothing to compare with yet.

## What It Detects

| Change | Severity | Meaning |
|--------|----------|---------|
| `column_removed` | breaking | The column is gone |
| `column_renamed` | breaking | A column is gone and a new one of the same kind of type is close to its position |
| `type_narrowed` | breaking | For example BIGINT to INTEGER |
| `type_changed` | warning | For example VARCHAR to DATE |
| `nullable_changed` | warning | NOT NULL was added or removed |
| `type_widened` | info | For example INTEGER to BIGINT |
| `column_added` | info | A new column |
| `order_changed` | info | The columns changed places. Only with `track_ordering: true` |

A rename is a guess. Check it before you act on it.

## Impact

For every change, each model downstream of the source gets one of three labels:

| Impact | Meaning |
|--------|---------|
| `direct` | The model reads a changed column, or uses `SELECT *` on the source |
| `transitive` | The model reads another model that depends on the source |
| `safe` | The model reads the source, and none of the changed columns |

A direct impact comes with the columns, the line numbers and a suggested fix, such as "Update `cust_name` to `full_name` in `silver.customers`". A Python model that reads the source is always `direct`, because havn cannot see which columns a function uses.

## In the Web UI

Open **Schema drift** under **Observe**. **All checks** under **Quality** has the last result for each table. The page has three views:

- **check**: every source, when it was last checked and whether it had changed. Click **Run schema check** to compare every source with its last recorded schema. Each change is listed with its severity, and the affected models below it.
- **diffs**: earlier changes, newest first. Select one to see the affected models. **Dismiss** marks a model as dealt with.
- **history**: every source and whether it exists in the warehouse. Select one to see each recorded schema with its time, number of columns and hash.

## Fixing a Model

Change the column in the model and build it again. When the source renamed a column that many models pass on, `havn rename-column` renames it across all of them; see the [CLI Reference](cli-reference.md). The API also has a plain search and replace for one file, `POST /api/sentinel/apply-fix`.

## Configuration

```yaml
# project.yml
sentinel:
  enabled: true
  on_change: pause          # pause | warn | continue
  track_ordering: false
  rename_inference: true
```

| Option | Default | Description |
|--------|---------|-------------|
| `enabled` | `true` | Check the sources at all |
| `on_change` | `pause` | `pause` stops `havn transform` on a breaking change. With `warn` or `continue` it prints the change and builds |
| `track_ordering` | `false` | Report columns that changed places |
| `rename_inference` | `true` | Report a removed and an added column as a rename when they look like one |

`auto_fix` and `select_star_warning` are accepted too, but nothing uses them yet.

## API

| Endpoint | Permission | Purpose |
|----------|------------|---------|
| `POST /api/sentinel/check` | read | Check every source. Returns the changes and their impact |
| `GET /api/sentinel/diffs?limit=50` | read | Recent changes |
| `GET /api/sentinel/impacts/{diff_id}` | read | Models affected by one change |
| `GET /api/sentinel/sources` | read | Sources, whether each exists, and how the last check of it went |
| `GET /api/sentinel/history/{source_name}?limit=20` | read | Recorded schemas of one source |
| `POST /api/sentinel/resolve` | write | Dismiss an impact: `diff_id`, `model_name` |
| `POST /api/sentinel/apply-fix` | write | Replace a name in one file: `model_path`, `old_name`, `new_name` |

## Where It Is Stored

The recorded schemas and changes are in `.havn/metadata/sentinel.duckdb`, outside the warehouse. Each copy of the project has its own file, which git ignores. It has the tables `schema_snapshots`, `schema_diffs` and `impact_records`.

## Related Pages

- [Contracts](contracts.md): fail when a table does not have the columns you declared
- [Quality](quality.md): freshness, profiles and assertions
- [Pipelines](pipelines.md): what a run does, step by step
- [Configuration](configuration.md): every key in project.yml
