# Connectors

Connectors automate data ingestion from external sources. havn includes pre-built connectors for databases, SaaS APIs, file storage, and webhooks. Each connector tests the connection, discovers available resources, generates an ingest script, and updates `project.yml`.

## Available Connectors

| Connector | Type | Description |
|-----------|------|-------------|
| PostgreSQL | `postgres` | PostgreSQL database tables |
| MySQL | `mysql` | MySQL/MariaDB database tables |
| CSV Files | `csv` | Local or remote CSV files |
| Spreadsheet | `spreadsheet` | One sheet of an `.xlsx` or CSV file, with Norwegian numbers and dates |
| Stripe | `stripe` | Stripe payments data |
| Shopify | `shopify` | Shopify e-commerce data |
| HubSpot | `hubspot` | HubSpot CRM data |
| Tripletex | `tripletex` | Customers, invoices and the general ledger from Tripletex (Norwegian accounting) |
| Google Sheets | `google_sheets` | Google Spreadsheets |
| REST API | `rest_api` | Generic REST API endpoints |
| S3/GCS | `s3_gcs` | Amazon S3 or Google Cloud Storage files |
| Webhook | `webhook` | Receive webhook data via HTTP POST |
| Snowflake | `snowflake` | Snowflake data warehouse (Arrow transfer) |
| BigQuery | `bigquery` | Google BigQuery (Arrow transfer) |
| Redshift | `redshift` | Amazon Redshift (via DuckDB postgres extension) |

List all available connectors:

```bash
havn connectors available
```

## Setting Up a Connector

### Interactive Setup

Use `havn connect` to set up a connector interactively:

```bash
# PostgreSQL
havn connect postgres --host localhost --database mydb --user admin --password secret

# Stripe
havn connect stripe --api-key sk_live_xxx

# CSV file
havn connect csv --path /data/customers.csv

# Excel or CSV file with Norwegian numbers and dates (path relative to the project)
havn connect spreadsheet --set file=data/budget.xlsx

# Google Sheets
havn connect google-sheets --set spreadsheet_id=1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms

# With JSON config
havn connect postgres --config '{"host":"db.prod","database":"app","user":"ro","password":"s3cret"}'

# From a config file
havn connect postgres --config ./postgres.json
```

The setup process:

1. **Tests the connection** -- Verifies credentials and connectivity
2. **Discovers resources** -- Lists available tables, endpoints, or sheets
3. **Generates an ingest script** -- Creates `ingest/connector_<name>.py`
4. **Updates project.yml** -- Adds the connection and creates a sync stream
5. **Stores secrets in .env** -- Passwords and API keys go to `.env`, not `project.yml`

### Configuration Options

```bash
havn connect <type> [OPTIONS]

Options:
  --name, -n          Connection name (default: auto-generated)
  --tables, -t        Comma-separated tables to sync
  --schema, -s        Target schema (default: landing)
  --schedule          Cron schedule for automatic sync
  --test              Only test the connection
  --discover          Only list available resources
  --config, -c        JSON string or file path with params
  --set key=value     Set individual parameters (repeatable)
```

Convenience shortcuts for common parameters:

```bash
  --host              Hostname
  --port              Port number
  --database          Database name
  --user              Username
  --password          Password
  --url               URL
  --api-key           API key
  --token             Access token
  --path              File or bucket path
```

## Managing Connectors

### List Configured Connectors

```bash
havn connectors list
```

Shows all connectors in `project.yml` with their type, script path, and status.

### Test a Connection

```bash
havn connectors test prod_postgres
```

Verifies that the connection still works with the stored credentials.

### Sync Data

```bash
havn connectors sync prod_postgres
```

Runs the generated ingest script for a connector.

### Regenerate Script

```bash
havn connectors regenerate prod_postgres
```

Re-discovers resources and regenerates the ingest script. Useful when the connector code is updated or configuration changes.

### Remove a Connector

```bash
havn connectors remove prod_postgres
```

Deletes the ingest script and removes the connection from `project.yml`.

## Connector Architecture

Each connector implements the `BaseConnector` contract:

- `test_connection(config)` -- Verify the connection works
- `discover(config)` -- List available tables/resources
- `generate_script(config, tables, target_schema)` -- Emit a Python ingest script

The generated ingest script is a standard havn Python script that uses the `db` DuckDB connection. You can customize it after generation.

### Secret Handling

Connector parameters marked as `secret` (passwords, API keys, tokens) are:

1. Stored in `.env` as environment variables (e.g., `PROD_POSTGRES_PASSWORD=...`)
2. Referenced in `project.yml` as `${ENV_VAR_NAME}` placeholders
3. Never written to `project.yml` in plaintext

## Webhook Connector

The webhook connector receives data via HTTP POST and stores it in a landing table:

```bash
havn connect webhook --name orders_webhook --set table_name=orders
```

Once configured, send data to the webhook endpoint. The last part of the URL names the inbox table, so it must match `table_name`. The server refuses a request without the shared secret:

```bash
export HAVN_WEBHOOK_SECRET=change-me      # set where `havn serve` runs

curl -X POST http://localhost:3000/api/webhook/orders \
  -H "Content-Type: application/json" \
  -H "X-Havn-Webhook-Secret: change-me" \
  -d '{"order_id": 123, "amount": 99.99}'
```

Use `HAVN_WEBHOOK_SECRET_ORDERS` to set a secret for one webhook only. For local development, `HAVN_WEBHOOK_OPEN=true` turns the check off. Payloads are capped at 5 MB.

Data is stored in `landing.<name>_inbox` (here `landing.orders_inbox`) with columns: `id`, `received_at`, `payload` (JSON).

## Warehouse Connectors

Install optional dependencies for warehouse connectors:

```bash
pip install havn[snowflake]     # Snowflake
pip install havn[bigquery]      # BigQuery
pip install havn[redshift]      # Redshift (uses DuckDB postgres extension, no extra deps)
pip install havn[warehouses]    # All warehouse connectors
```

### Snowflake

```bash
havn connect snowflake --set account=xy12345.us-east-1 --set warehouse=COMPUTE_WH \
  --user myuser --password secret --database PROD --tables customers,orders
```

Supports full and CDC incremental sync. Data is transferred via Arrow (`fetch_arrow_all()`) for high throughput.

### BigQuery

```bash
havn connect bigquery --set project_id=my-gcp-project --set dataset=analytics \
  --set service_account_b64=<base64-encoded-json> --tables events,users
```

Uses Arrow transfer via `to_arrow()`. Service account credentials are base64-encoded and stored in `.env`.

### Redshift

```bash
havn connect redshift --host my-cluster.abc123.us-east-1.redshift.amazonaws.com \
  --database analytics --user admin --password secret --tables orders,products
```

Uses DuckDB's built-in postgres extension for direct connectivity with no additional Python dependencies.

## Connector Health

Check the last sync status for each connector:

```bash
# Via API
curl http://localhost:3000/api/connectors/health
```

Returns the most recent run status, timestamp, and duration for each ingest script.

## Related Pages

- [CDC](cdc) -- Incremental sync with change data capture
- [Configuration](configuration) -- Connection configuration in project.yml
- [Pipelines](pipelines) -- Running connectors as pipeline steps
- [API Reference](api-reference) -- Connector API endpoints
