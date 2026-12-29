# Power BI, Tableau and Excel

`havn serve` answers outside tools in two ways. Power BI, Tableau and anything else that connects to PostgreSQL (psql, DBeaver, Metabase, Grafana, a Python script) use the PostgreSQL endpoint: the tool sends SQL, havn runs it on the warehouse and sends the rows back. Excel uses the OData feed, which it reads without anything installed.

Both go through the same query layer as the web interface. A person signs in with their havn user name and password and gets what that user may see: masked columns come back masked, [row policies](governance.md) hide rows, and nothing can be written. A query from Power BI is in the audit log like a query from the SQL editor.

## Start the endpoint

```bash
havn serve --auth --host 0.0.0.0 --pg-port 5432 --pg-cert fullchain.pem --pg-key privkey.pem
```

or in `project.yml`:

```yaml
server:
  postgres:
    port: 5432
    cert: certs/fullchain.pem     # relative to the project folder
    key: certs/privkey.pem
```

An administrator can also turn it on and off while the server runs: **Settings > Power BI and Tableau**. It opens the port at once and writes the port, and the certificate if there is one, to `server.postgres` in `project.yml`, so it is on after a restart too. Turning it off closes the port and ends the connections that are open. Where the port was given with `--pg-port` or `HAVN_PG_PORT`, that decides and the page only shows it.

The endpoint is off from the start, because it opens a port. Without `--pg-port`, `server.postgres.port` or the switch it stays off. The OData feed needs no setting: it is at `/odata/` on the web server.

| Option | Environment | `server.postgres` | Meaning |
|---|---|---|---|
| `--pg-port` | `HAVN_PG_PORT` | `port` | Port to listen on. Off when not given |
| `--pg-host` | `HAVN_PG_HOST` | `host` | Address to listen on. Default: the web server's `--host` |
| `--pg-cert` | `HAVN_PG_CERT` | `cert` | Certificate file (PEM, with its chain) |
| `--pg-key` | `HAVN_PG_KEY` | `key` | Private key file (PEM) |
| `--pg-tls` | `HAVN_PG_TLS` | `tls` | `required` (default), `proxy` or `off`. See [Encryption](#encryption) |
| `--pg-proxy-protocol` | `HAVN_PG_PROXY_PROTOCOL` | `proxy_protocol` | With `proxy`: the proxy opens every connection with a PROXY protocol header. See [Behind a proxy](#behind-a-proxy) |
| | | `public_host`, `public_port` | The address people connect to, when it differs from the one havn listens on (behind a proxy or a port mapping). Used in the connection details and the files below |

## Connect

In the web interface, **Connect a BI tool** (engineer view, on a table) and **Use the numbers in Power BI, Excel or Tableau** (simple view) show the details for the person signed in and hand out the files.

| | |
|---|---|
| Server | the host name of your havn server |
| Port | the `--pg-port` |
| Database | `havn` |
| User name and password | your havn sign-in |
| Encryption | on (SSL mode `require`) |

### Power BI

**Open in Power BI** downloads a `.pbids` file. Opening it starts Power BI Desktop on the warehouse; Power BI asks for the user name and password (choose **Database**, not Windows) and shows the tables to pick from. The file holds the address and nothing else.

By hand: **Get data > PostgreSQL database**, server `host:port`, database `havn`. Both **Import** and **DirectQuery** work.

- Power BI checks the server's certificate. It has to be one the computer trusts for the host name you connect to, which in practice means a certificate from a public authority such as Let's Encrypt. A self-signed certificate is refused by Power BI.
- A report published to the Power BI service connects with one stored sign-in, and everyone who opens the report sees what that user sees. Make a havn user for the report, with the role and the row policies its readers should have.

### Tableau

**Open in Tableau** on a table downloads a `.tds` file for that table. Opening it starts Tableau on the table and asks for the password. By hand: **Connect > To a server > PostgreSQL**, with the details above and **Require SSL** ticked. If Tableau asks for a driver, install the PostgreSQL driver from Tableau's driver page.

Tableau works with live connections and with extracts. It cannot create its temporary tables here, and falls back to queries without them.

### Excel

**Data > Get Data > From Other Sources > From OData Feed**, address `https://<your server>/odata/`. Choose **Basic** and give your havn user name and password. On a local server without sign-in, choose **Anonymous**. The Navigator lists each table and view as `schema_table`, for example `gold_revenue_by_month`.

Power Query sends the filters, column choices, sorting and row limits it can to havn, where they run in the warehouse. Each row carries a column `havn_row`; remove it in Power Query if you do not want it.

Excel reads a table once and keeps a copy in the workbook; **Refresh** reads it again. Whoever opens the workbook sees the copy, so a workbook made by an admin holds what the admin saw.

### Other tools

Anything that speaks the PostgreSQL protocol version 3 with password sign-in can connect:

```bash
psql "host=havn.example.com port=5432 dbname=havn user=kari sslmode=require"
```

```python
import psycopg
with psycopg.connect("host=havn.example.com port=5432 dbname=havn user=kari password=... sslmode=require") as conn:
    rows = conn.execute("SELECT * FROM gold.orders WHERE year = %s", [2025]).fetchall()
```

Tested with psql 16, the PostgreSQL JDBC driver 42.2 and 42.7 (Tableau, DBeaver), and Npgsql 4.0 and 8.0 (Power BI, .NET).

## Who gets in, and what they see

- With `--auth`, the user name and password are those of a havn user. Any role may connect; the role decides what is masked, which rows are hidden, and the time a query may take (admin 300 s, editor 120 s, viewer 60 s).
- Without `--auth` there are no users, and everyone who connects is the local admin. The endpoint then listens on this machine only, and refuses to start on another address.
- A wrong password and an unknown user get the same answer. Failed attempts are limited as in the web interface: 10 per 15 minutes for one user name from one address, 50 for one user name from all addresses, and 20 per minute from one address. Each failed attempt is in the audit log with its address.
- A sign-in has 15 seconds from the first byte to the password.
- The account is looked up again as statements run, about once a second. A user who is removed, or whose password changes, loses the open connection with error `57P01`. A changed role or changed attributes apply from the next statement, and results still open are closed.
- 100 connections at most, 20 for one user. One user can have 4 warehouse queries open at a time over the endpoint, and all users together 6, so the web interface keeps its share of the server.

What comes back is decided by havn's query layer, the same as for `POST /api/query`:

- A masked column comes back masked. Filtering, sorting or joining on it is refused, so its value cannot be worked out by asking.
- Row policies are applied to every table the query reads.
- `_havn`, havn's own tables, is for admins. Nobody else reads a row of it, and it is not in the table list, in `SHOW ALL TABLES` or in DuckDB's own catalog functions for them.
- An account locked to the [simple view](simple-view.md) may connect, since the simple view sends its people here. It reads the warehouse as its role allows and never `_havn`.
- Reading files on the server (`read_csv`, `read_parquet` and the like) is refused.

## What is answered

| | |
|---|---|
| Queries | `SELECT` in PostgreSQL's dialect, translated to DuckDB's and run on the warehouse. Parameters, prepared statements and fetching a result in parts work, in text and in binary form |
| The catalog | `pg_catalog` and `information_schema` describe the warehouse's schemas, tables, views and columns the way a PostgreSQL server would. BI tools read them to fill their table lists. The description is kept beside the warehouse and rebuilt every 20 seconds, so a new table shows up within that time |
| Session commands | `SET`, `SHOW`, `BEGIN`, `COMMIT`, `ROLLBACK`, `DISCARD` and the rest of what drivers send when they connect are accepted. There are no real transactions: every query reads the warehouse as it is when it runs |
| Cancel | A tool's cancel request stops the running query |
| Idle results | A result that is only partly read is closed when the tool asks for no more rows for two minutes, and any result after 30 minutes. The time limit of the role counts the warehouse's own time over the whole query, every batch of rows added up, and none of the time the tool takes to read them. Reading three million rows of eight columns takes the warehouse about three seconds, so a whole table can be read; raise the role's limit for tables of hundreds of millions of rows. A query whose tool has hung up is stopped within a second |
| What a connection keeps | 512 prepared statements with 8 MB of text in all, and 64 bound statements with 16 MB of parameters in all. Beyond that the answer is `53400` |

Refused, with an error the tool shows:

| Statement | Error |
|---|---|
| `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP`, temporary tables, `COPY` | `25006` havn is read only over this connection |
| `DECLARE CURSOR`, `FETCH` | `0A000` cursors are not supported |
| A query that joins catalog tables with warehouse tables | `0A000` |
| A filter, sort or join on a masked column | `42501` |
| A query that runs longer than the role's time, or is cancelled | `57014` |
| A statement of more than 200,000 characters, more than 100 statements in one message, more than 65,535 parameters | `54000`, `54023` |
| A catalog query that returns more than 200,000 rows or runs for more than 15 seconds | `54000`, `57014` |
| More queries at once than the endpoint allows | `53300`, after a wait |

### Types

| DuckDB | PostgreSQL |
|---|---|
| `TINYINT`, `SMALLINT`, `UTINYINT` | `int2` |
| `INTEGER`, `USMALLINT` | `int4` |
| `BIGINT`, `UINTEGER` | `int8` |
| `HUGEINT`, `UBIGINT`, `DECIMAL(p,s)` | `numeric` |
| `REAL`, `DOUBLE` | `float4`, `float8` |
| `BOOLEAN` | `bool` |
| `VARCHAR` | `text` |
| `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMP WITH TIME ZONE` | `date`, `time`, `timestamp`, `timestamptz` (sent in UTC) |
| `INTERVAL` | `interval` (months are sent as 30 days each) |
| `UUID`, `BLOB` | `uuid`, `bytea` |
| Lists, structs, maps | `text`, as JSON |

### Where it differs from PostgreSQL

The SQL runs on DuckDB. Most of what a BI tool writes means the same in both. Known differences:

- `/` between two whole numbers gives a decimal number (`1 / 2` is `0.5`). PostgreSQL gives `0`.
- `numeric` without a size is `DECIMAL(38, 8)`: 30 digits before the decimal point and 8 after.
- A column that is masked for you is `text`, whatever its type in the warehouse.
- Functions that only PostgreSQL has may be missing. The error names the function.

## Encryption

Sign-in sends the password over the connection, so the connection has to be encrypted whenever it leaves the machine. `--pg-tls` decides how:

| Mode | Who may connect without encryption |
|---|---|
| `required` (default) | Programs on the same machine. Everyone else must encrypt, and is refused if havn has no certificate |
| `proxy` | The same, and the [trusted proxies](auth.md#behind-a-reverse-proxy), which encrypt on havn's behalf |
| `off` | Everyone. Passwords and data cross the network readable. For a closed network or a test |

With `required` and no certificate, the endpoint works for this machine only and says so when it starts.

The certificate is read when the server starts. After renewing it, restart havn.

### Behind a proxy

A proxy that ends the encryption itself (Traefik, HAProxy, nginx with `stream`) needs three things:

1. It has to understand how PostgreSQL starts encryption: the client first asks in plain text, and only then starts TLS. Traefik 3 does this for a TCP router with TLS; HAProxy and nginx pass the connection through and leave the encryption to havn, which then needs the certificate itself (`required` mode).
2. havn has to trust it: `--pg-tls proxy` together with `--trusted-proxy <the proxy's address or network>`.
3. To have each person's own address in the rate limits and the audit log, let the proxy send the PROXY protocol header (version 1 or 2) and say so with `--pg-proxy-protocol` (`server.postgres.proxy_protocol: true` in `project.yml`). havn reads the header from trusted proxies only, and only when told the proxy sends it: a proxy that sends none passes the client's first bytes on, and a client could put a header of its own there. Without it, sign-in attempts are limited for each user name but not for each address.

A program on the same machine that forwards connections from outside (an SSH tunnel, a port forwarder) looks like a local program to havn. In `required` mode its connections are let in without encryption. Do not put one in front of the endpoint unless it encrypts.

## The OData feed

The feed is at `/odata/` on the web server and follows OData version 4:

| Address | Answer |
|---|---|
| `/odata/` | The tables and views you may read |
| `/odata/$metadata` | Their columns and types |
| `/odata/<schema>_<table>` | The rows |
| `/odata/<schema>_<table>/$count` | The number of rows |

`$select`, `$filter` (comparisons, `and`, `or`, `not`, arithmetic, and the string and date functions Power Query sends), `$orderby`, `$top`, `$skip` and `$count=true` are supported. A table is sent whole, as a stream, and compressed when the client accepts it; 240,000 rows of 10 columns take about 1.5 seconds to send.

Six tables can be on their way at once, four of them to one person; a request beyond that waits half a minute and then gets `429`. A reader that takes nothing for two minutes is dropped, and so is a table that takes more than 30 minutes to send.

Sign in with Basic authentication (user name and password of a havn user) or with a [token](auth.md#tokens). Basic sign-in sends the password with every request, so use HTTPS for any server that is not on your own machine. Failed sign-ins are limited as for the endpoint.

Every request runs through havn's query layer as the person who signed in: masked columns arrive masked, row policies decide which rows arrive, and a filter or a sort on a masked column is refused.

Every row has a column `havn_row`, its number in the answer. OData wants a key for each table and the warehouse's tables have none, so this stands in for it.

Not supported: writing back, relationships between tables (`$expand`), grouping in the feed (`$apply`; Power Query groups after loading), `$search` and paging links. Excel cannot read a number of more than 28 digits. Timestamps without a time zone are sent as UTC.

## Flight and the SQL API

[Arrow Flight](flight-sql.md) and the [SQL API](sql-api.md) remain for notebooks and scripts that want Arrow or JSON. The PostgreSQL endpoint is the one for tools that expect a database.
