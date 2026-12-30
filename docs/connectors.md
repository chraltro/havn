# Connectors

A connector loads data from a database, a service or a file into the `landing` schema. havn tests the connection, finds the tables, writes an ingest script for you and adds the connection to `project.yml`.

## Available Connectors

| Connector | Type | What it loads |
|-----------|------|---------------|
| PostgreSQL | `postgres` | Tables from a PostgreSQL database |
| MySQL | `mysql` | Tables from a MySQL or MariaDB database |
| Snowflake | `snowflake` | Tables from Snowflake |
| Google BigQuery | `bigquery` | Tables from BigQuery |
| Amazon Redshift | `redshift` | Tables from Redshift |
| Databricks | `databricks` | Tables from a Databricks SQL warehouse or Unity Catalog |
| CSV, Parquet or JSON file | `csv` | A file, a folder or a pattern such as `data/*.csv`, in the project or elsewhere on the machine, or one file at a web address. See [Several files](#several-files) |
| Spreadsheet | `spreadsheet` | One sheet of an `.xlsx` or CSV file, with Norwegian numbers and dates |
| S3 / GCS | `s3_gcs` | CSV, Parquet or JSON files in an S3 or Google Cloud Storage bucket |
| Google Sheets | `google_sheets` | Every sheet of a public or shared spreadsheet, or the ones you choose |
| REST API | `rest_api` | JSON, CSV or Parquet from an HTTP address, page by page if needed |
| Webhook | `webhook` | Data that another service sends to havn |
| Stripe | `stripe` | Every list in the Stripe API that belongs to the account |
| Shopify | `shopify` | Every list in the Shopify API that the token may read |
| HubSpot | `hubspot` | Every kind of object in HubSpot, the ones you have made included |
| Tripletex | `tripletex` | Every list in the Tripletex API that belongs to the company (Norwegian accounting) |
| Sample company | `demo_accounting` | Invented accounting data for a Norwegian company, to try havn with |
| Sample webshop | `demo_webshop` | Invented orders for the webshop of the same company |

`havn connectors available` prints the list. `havn connect <type>` without parameters prints the parameters of that type.

## Setting Up a Connector

### In the Web UI

Open **Data Sources** under **Data**. It offers three ways in:

- **Upload file**: load one Excel, CSV, Parquet or JSON file once. You see the first rows before you import. A column where every value is an amount written like `196 000,00` becomes numbers.
- **Database Import**: copy one table once from PostgreSQL, MySQL or SQLite. Snowflake, BigQuery, Databricks and
  Redshift stand in the same list and lead to their connector.
- **Recurring Connector**: choose a connector, fill in its parameters, test the connection, pick the tables, and set a schedule.

**Manage Connectors** lists the connectors you have, with the schedule and the next run of each. **Edit** changes the settings, such as a path, and the schedule. The connection is tested first, and the script is written again. When you have edited the script yourself, havn shows the lines that would be lost and saves nothing until you say so. **Regenerate** shows the same before it writes the script again. A password you leave empty stays as it is.

### On the Command Line

```bash
havn connect postgres --host localhost --database mydb --user admin --password secret
havn connect stripe --api-key sk_live_xxx
havn connect csv --path /data/customers.csv
havn connect csv --path data/payroll                                  # a table for each file
havn connect csv --path "data/orders/*.csv" --set table_name=orders   # all of them in one table
# Excel or CSV file with Norwegian numbers and dates (path relative to the project)
havn connect spreadsheet --set file=data/budget.xlsx
havn connect google-sheets --set spreadsheet_id=1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms
havn connect s3-gcs --path s3://my-bucket/data/ --set aws_access_key_id=... --set aws_secret_access_key=...
havn connect rest-api --url https://api.example.com/v1/data --set auth_header="Bearer ..."
havn connect postgres --config ./postgres.json
```

#### Several Files

With a folder or a pattern as the path, one connection loads several files. Each file becomes a table named after it, and you choose which ones when you set it up. A file that comes later is named in the log of the next sync, and is loaded once you set up the connection again with the same name.

Give the table a name, and all the files go into that one table. Their columns are matched by name, and a new file in the folder is loaded at the next sync by itself. A pattern can be used in the name of the file, not in the name of a folder, and finds at most 200 files.

#### Columns and Types

Before you create a connection to a file, the web UI shows the columns of each table, their types and the first rows. Choose another type for a column when havn found the wrong one. The choice is kept in the connection as `types`, such as `payslips.zip_code: VARCHAR, amount: DECIMAL(18,2)`. A column read as `VARCHAR` keeps the text as it stands in the file.

`--config` takes a JSON object, as a file or as text. `--set key=value` sets any parameter of the connector and can be repeated. These options are shortcuts for the common ones: `--host`, `--port`, `--database`, `--user`, `--password`, `--url`, `--api-key`, `--token` (the parameter `access_token`) and `--path`.

| Option | Meaning |
|--------|---------|
| `--name`, `-n` | Name of the connection. Made from the type and the database if you leave it out |
| `--tables`, `-t` | Tables to load, separated by commas. All of them if you leave it out |
| `--schema`, `-s` | Target schema (default: `landing`) |
| `--schedule` | Cron schedule for the sync |
| `--overwrite` | Replace the connection that has this name. Without it, a name that is taken is refused |
| `--test` | Only test the connection |
| `--discover` | Only list what the source has |

### What It Creates

1. `ingest/connector_<name>.py`, an ordinary ingest script. You may edit it. **Regenerate** overwrites it.
2. An entry under `connections:` in `project.yml`.
3. A stream `sync-<name>` in `project.yml`, which runs the script and then builds the models that read what it loaded, with everything built from them. Most connectors have a default schedule, such as `0 6 * * *` for the databases; the scheduler has to be running for it to matter. See [Scheduler](scheduler.md).
4. Secrets in `.env`. A password, key or token is saved there under a name such as `PROD_POSTGRES_PASSWORD`, and `project.yml` and the script refer to that name.

## Every Table and Every Column

A connector lists all the source has, and you choose what to load.

- **Databases.** Tables and views in every schema you may read. Those outside the schema of the connection are listed with their schema, such as `sales.orders`, and land as `landing.sales_orders`. A MySQL connection reads one database, so another database on the same server needs a connection of its own.
- **Google Sheets.** Leave the name of the sheet empty to choose among all of them.
- **Services.** Every list the API has is there under its name. A list your key does not open, or that belongs to a module the company does not have, is skipped. The log names it: `Not loaded: <table>. HTTP 403`. The other lists are loaded.

Every column of a chosen table is loaded. To leave some out, name them in `project.yml` under the table's name in `landing`. They are never written to the warehouse. A column that tells the rows apart, such as `id`, is loaded all the same.

```yaml
connections:
  tripletex:
    type: tripletex
    leave_out:
      tripletex_customer: [email, phone_number]
```

Run `havn connectors regenerate` afterwards. In the simple view the columns are chosen in the form.

## Managing Connectors

```bash
havn connectors list                       # the connectors in project.yml
havn connectors test prod_postgres         # does the connection still work?
havn connectors sync prod_postgres         # run the ingest script now
havn connectors regenerate prod_postgres   # write the ingest script again
havn connectors remove prod_postgres       # delete the script, the connection and the stream
```

`regenerate` reads the parameters from `project.yml` and keeps the tables and the schema of the script that is there. Anything else you changed in the script by hand is lost. Run it once for each connection made before 0.8.6: scripts written since then keep passwords out of the run log and do not lose rows when a load fails halfway.

## Loading Only New Rows

The database connectors take a `cdc_column`, such as `updated_at`. The script then fetches only the rows with a higher value than last time. Give them a `key_column` too, such as `id`, when rows change or are deleted in the source. See [Change Data Capture](cdc.md).

```bash
havn connect postgres --name crm --host db.example.com --database crm --user ro --password secret \
  --tables customers,orders --set cdc_column=updated_at
```

## Webhook Connector

```bash
havn connect webhook --name orders_webhook --set table_name=orders --set secret=change-me
```

Other services can now send JSON to the server. The last part of the address names the table, so it must be the same as `table_name`. A request without the shared secret is refused:

```bash
curl -X POST http://localhost:3000/api/webhook/orders \
  -H "Content-Type: application/json" \
  -H "X-Havn-Webhook-Secret: change-me" \
  -d '{"order_id": 123, "amount": 99.99}'
```

The data arrives in `landing.orders_inbox` with the columns `id`, `received_at` and `payload` (JSON). The connector's ingest script moves it on to `landing.orders`, with a column for each field. An object becomes one row, a list of objects one row each. Lists and objects inside a field stay JSON. A field nobody sent before gets a new column.

Without a secret on the connector, set `HAVN_WEBHOOK_SECRET` where `havn serve` runs, or `HAVN_WEBHOOK_SECRET_ORDERS` for this webhook only. `HAVN_WEBHOOK_OPEN=true` turns the check off, for development on your own machine. One request can hold up to 5 MB.

For many small events there is a second endpoint that collects them in batches; see [Streaming Ingestion](streaming.md#webhooks).

## Warehouse Connectors

Some need an extra Python package:

| Connector | Install |
|-----------|---------|
| Snowflake | `pip install "havn[snowflake]"` |
| BigQuery | `pip install "havn[bigquery]"` |
| Databricks | `pip install databricks-sql-connector` |
| Redshift | Nothing. It uses DuckDB's Postgres extension |

```bash
havn connect snowflake --user myuser --password secret --database PROD \
  --set account=xy12345.eu-west-1 --set warehouse=COMPUTE_WH --tables customers,orders

havn connect bigquery --set project=my-gcp-project --set dataset=analytics \
  --set credentials_json=<base64 of the service account key> --tables events,users

havn connect redshift --host my-cluster.abc123.us-east-1.redshift.amazonaws.com \
  --database analytics --user admin --password secret --tables orders,products

havn connect databricks --host adb-123.4.azuredatabricks.net --token dapi... \
  --set http_path=/sql/1.0/warehouses/abc123 --set catalog=main --tables orders
```

## API

| Endpoint | Permission | Purpose |
|----------|------------|---------|
| `GET /api/connectors/available` | read | Connector types and their parameters |
| `GET /api/connectors` | read | Connectors in this project. Passwords, tokens and keys are shown as `***` |
| `GET /api/connectors/health` | read | Last run of every ingest script |
| `POST /api/connectors/test` | execute | Test a connection: `connector_type`, `config` |
| `POST /api/connectors/discover` | execute | List what the source has: `connector_type`, `config` |
| `POST /api/connectors/setup` | execute | Set one up: also `connection_name`, `tables`, `target_schema`, `schedule` |
| `POST /api/connectors/sync/{connection_name}` | execute | Run it now |
| `POST /api/connectors/regenerate/{connection_name}` | execute | Write the script again |
| `PUT /api/connectors/{connection_name}` | execute | Change settings or the schedule |
| `DELETE /api/connectors/{connection_name}` | write | Remove it |

For a one-time import, `POST /api/upload` takes a file as form data and saves it in `data/` in the project. `POST /api/import/preview-file` and `POST /api/import/file` then take its `file_path`, and the import also a `target_schema` and a `target_table`. `POST /api/import/from-connection` copies one table from a database: `connection_type`, `params`, `source_table`, `target_schema`, `target_table`.

## Writing Your Own

For one source, write an [ingest script](pipelines.md). To add a connector type to havn itself, subclass `BaseConnector` in `src/havn/engine/connector.py`:

- `test_connection(config)` checks that the connection works
- `discover(config)` lists the tables
- `generate_script(config, tables, target_schema)` returns the ingest script

## Related Pages

- [Change Data Capture](cdc.md): fetch only what changed
- [Streaming Ingestion](streaming.md): events as they happen
- [Pipelines](pipelines.md): ingest scripts and what runs when
- [Configuration](configuration.md): connections in project.yml
