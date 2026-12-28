# Seeds

A seed is a CSV file in the project that havn loads as a table. Use seeds for small lists that change rarely and belong with the code: country codes, status names, a mapping between accounts and departments.

## Adding a Seed

Put the file in `seeds/`. The file name becomes the table name:

```
my-project/
  seeds/
    country_codes.csv      # becomes seeds.country_codes
    magnitude_scale.csv    # becomes seeds.magnitude_scale
```

The first line must have the column names:

```csv
code,name,magnitude_min,magnitude_max
minor,Minor,2.0,3.9
light,Light,4.0,4.9
moderate,Moderate,5.0,5.9
```

DuckDB works out the types. Only files directly in `seeds/` are loaded, and an empty file gives a table with one column, `empty_file`, so the models that read it still build.

## Loading

```bash
havn seed                            # load the files that changed
havn seed --force                    # load all of them
havn seed --schema reference_data    # another schema than `seeds`
havn seed --env prod                 # into another environment
```

havn remembers a hash of every file and skips the ones that are the same as last time.

A stream can load seeds as a step:

```yaml
streams:
  full-refresh:
    steps:
      - seed: [all]
      - ingest: [all]
      - transform: [all]
```

`havn transform` and the jobs in `orchestration/` do not load seeds. Run `havn seed` first when a file has changed.

## Using a Seed in a Model

```sql
@config materialized=table, schema=silver

SELECT
    e.earthquake_id,
    e.magnitude,
    m.name AS magnitude_category
FROM bronze.earthquakes AS e
LEFT JOIN seeds.magnitude_scale AS m
    ON e.magnitude BETWEEN m.magnitude_min AND m.magnitude_max
```

havn sees the reference in the `JOIN`. In the **DAG** the seed is one of the tables at the start of the graph.

Every line of the file becomes a row or stops the load: a line with too many or too few values is reported with its number, and nothing is loaded. Files saved by Excel on Windows (Windows-1252) and UTF-16 files are read as they are.

In the web UI you can edit the CSV file in the **Editor**, and look at the loaded table under **Tables**.

## API

```bash
curl http://localhost:3000/api/seeds          # list the files

curl -X POST http://localhost:3000/api/seeds \
  -H "Content-Type: application/json" \
  -d '{"force": false, "schema_name": "seeds"}'
```

Loading needs execute permission.

## Good to Know

- Keep seeds small, up to a few thousand rows. For more, write an ingest script.
- Commit the files to git.
- Seeds also help in a `test` environment with an in-memory warehouse, where nothing else is loaded.

## Related Pages

- [Pipelines](pipelines.md): streams and their steps
- [Sources](sources.md): tables that come from outside the project
- [Transforms](transforms.md): writing models
