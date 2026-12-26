# Arrow Flight SQL

`havn flight` serves query results as Arrow record batches over gRPC. Use it when a notebook or a script needs many rows: pandas, polars and R read Arrow directly, without parsing JSON.

## Start the Server

```bash
HAVN_FLIGHT_TOKEN=s3cret havn flight          # port 50051, token required
havn flight --host 127.0.0.1 --port 51000     # this machine only, no token
```

It opens the warehouse of the project in the current folder.

DuckDB allows one process to write, or several to read. While `havn serve` runs on the same warehouse file, every Flight query fails with a lock error. Point Flight at a copy of the warehouse, or use the [SQL API](sql-api.md) of the running server, which can return Arrow too.

## Python Client

The ticket is the SQL text:

```python
import pyarrow.flight as flight

client = flight.FlightClient("grpc://localhost:50051")

# Leave the options out if the server has no token.
options = flight.FlightCallOptions(
    headers=[(b"authorization", b"Bearer s3cret")]
)

ticket = flight.Ticket(b"SELECT * FROM gold.orders WHERE year = 2025")
table = client.do_get(ticket, options).read_all()   # pyarrow.Table

import polars as pl
df = pl.from_arrow(table)
```

This is plain Arrow Flight. The Flight SQL drivers for JDBC, ODBC and ADBC wrap the query in a message that havn does not read, so they do not work. For Power BI, Tableau and other tools that want a database to connect to, use the [PostgreSQL endpoint](bi-tools.md).

## Access

- `--token` or `HAVN_FLIGHT_TOKEN` sets one token for everybody. The client sends `Authorization: Bearer <token>`, or `Basic` with the token as the password.
- Without a token, anyone who reaches the port can query. The server listens on all network interfaces unless you pass `--host 127.0.0.1`.
- The warehouse is opened read-only, but the SQL is not checked. A query can read and write files on the server, and masking and row policies do not apply. Treat the token as admin access. [Governance](governance.md) says more.

## Related Pages

- [SQL API](sql-api.md): queries over HTTP, with users, roles and masking
- [Resources](resources.md): how many queries run at once
