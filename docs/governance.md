# Governance: row-level security, lineage-aware masking, governed Python

havn governs what a person sees at query time. Three things work together:

- **Column masking** (see `masking.md`): policies per `schema.table.column`.
- **Row-level security**: row policies per `schema.table`.
- **Lineage**: both follow column lineage into downstream models.

Every surface that hands warehouse rows to a person goes through one function,
`havn.engine.governance.govern_query(sql, viewer, conn)`: `/api/query`, CSV
export, EXPLAIN / EXPLAIN ANALYZE, table samples and profiles, dashboard
widgets, semantic-layer metrics, collaboration sessions, step previews, model
notebook views, notebooks run through the server, governed Python and the
`/v1/sql` statement API.

## Row policies

A row policy is a SQL boolean filter over one table's columns. It applies to
the roles and users it names (none named means everybody), minus its
exemptions (`admin` by default). Several policies that apply to the same
viewer on the same table are ANDed. A viewer no policy applies to is not
restricted.

The filter reads the viewer through functions that are replaced by literals
before the query runs:

| Function | Value |
|---|---|
| `havn_user()` | the viewer's username |
| `havn_role()` | the viewer's role |
| `havn_attr('region')` | a user attribute, NULL when unset (so the row is hidden) |
| `havn_attr_list('regions')` | an attribute as `VARCHAR[]` |

`{user.username}`, `{user.role}` and `{user.<attribute>}` are accepted as
shorthand, quoted or not.

```bash
havn rls add -t silver.customers -f "region = havn_attr('region')" --roles viewer,editor
havn rls list
havn rls remove --id <id>
```

API (admin only, `manage_users`, audit logged):

- `GET/POST /api/governance/row-policies`, `PUT/DELETE /api/governance/row-policies/{id}`
- `PUT /api/users/{username}/attributes` with `{"attributes": {"region": "north"}}`
- `POST /api/governance/preview` with `{"username", "sql"}`: the rows that user would see
- `GET /api/governance`: classifications, inherited policies, declassifications

Policies live in `_havn.row_policies`; attributes in `_havn.users.attributes`.

What is not read through a query is kept from those a mask or a row policy
applies to: the sample of a Pipeline Rewind snapshot of such a model, and,
through the file API, everything under `output/` and every file that is not
code or configuration. Those hold values as they were written.

Somebody a policy filters gets no query plan for that table: Explain, Profile
and `EXPLAIN` are refused, because DuckDB plans from what it knows of the whole
table. `duckdb_tables()` and `pg_class` leave the table's row count empty for
them, and so do the pages of the app: the number of rows a model built, the
rows of a run and the totals on the first page are counted over every row,
so they are empty for a reader a row policy filters on that table. A sum
over several tables leaves the filtered ones out, and the rows of a whole
run, or of a script that loads several tables, are empty for that reader.

The stored profile of a table (nulls and distinct values of each column, on
the Quality page) was measured over every value. It is shown only to readers
no mask and no row policy applies to on that table, and an anomaly found in
it is listed for the others without its figures. The same goes for what a
failed check or a failed build noted about such a table ("got 3 rows", or the
values that were not expected): the others see that it failed and when, and
a line that says the details are kept back. The size of a Pipeline Rewind
snapshot and the count in the generated documentation follow the row count.
The same holds wherever these facts are shown: the live view of a run, job
runs, contracts, alerts, deploys, versions, pull request builds, diffs, the
schedule history, live models, change feeds and the Performance page. A table
that was never built counts as protected, since what it reads is not known
yet. What a script printed is shown as before.

### How it is enforced

The rewriter resolves every relation the way DuckDB does (quoting, case,
`catalog.schema.table`, unqualified names), inlines every view whose body
reads a protected table, and replaces each protected table reference with
`(SELECT * FROM t WHERE <filter>) AS t`. Aliases, CTEs, subqueries, joins,
UNION, LATERAL and correlated subqueries all read the filtered rows. Masked
columns are handled the same way: the table becomes
`(SELECT * REPLACE (<mask> AS email) FROM t) AS t`, so no way of naming a
column gets behind the mask. The tables DuckDB's own parser finds in the
result are compared with the ones that were replaced. Then DuckDB plans the rewritten query (`EXPLAIN`) and the plan's table scans are
checked against what the rewrite accounts for; an extra scan of a governed
table (a path the rewriter did not see) refuses the query.

Refused for governed viewers: `_havn.*` (non-admins), SQL macros whose body
reads a governed table, `pragma_storage_info`, `stats()`, dynamic `PIVOT` over governed
data, views or models whose lineage could not be traced while they read
masked columns, and anything that does not parse while naming governed data.

UPDATE and DELETE by a governed user touch only the rows they see, and may not
read masked columns.

## Masking and row policies that follow lineage

Every model build records its column lineage in `_havn.model_lineage` (what a
table holds is what its model said when it was built). At query time:

- A column derived from a masked column (directly or through expressions)
  inherits the source policy's masking method and exemptions. Several masked
  sources: the strongest method, the intersection of exemptions.
- DuckDB's own parser is asked which columns the query names. When one of them
  is not in the lineage, or a part of the query brings in something its text does
  not show (`query_table()`, a star that cannot be expanded), the lineage counts
  as untraced. An untraced table that reads a masked column is refused to the
  policy's subjects, and so is everything made from it. `@declassify *` opens a SQL
  model, also one that reads an untraced table.
- A Python model has no column lineage. It counts as reading every table it
  names in `ref`, in SQL or anywhere else in its file and helpers, and cannot be
  opened itself. A SQL table built from it can.
- A record from an older havn is worked out again from the model's file. When the
  file was changed after the build, the table is refused until it is built.
- A column can be classified without a policy: `@pii email, phone` in the model.
  The classification propagates the same way, for reporting.
- `@declassify col: <reason>` stops inheritance at that column (`@declassify *`
  for all columns).
- A model reading a row-protected table carries the row filter when it passes
  the filter's columns through unchanged (renames are followed). If it does
  not (it aggregates them away), havn runs the model's query again for the
  policy's subjects, over the rows they may see: a manager who sees one
  department gets the totals of that department. This takes a SQL model with
  `materialized=table` whose file is as it was at the last build. Of any other
  model (incremental, snapshot, Python, changed since) the policy's subjects see
  **no rows**, unless the model says `@declassify rows: <reason>`.
- A policy on a view holds for the view and for what is made from it, and not
  for the tables the view reads. To cover those as well, put it on the table.
- Views inherit nothing. havn inlines them, so their rows are filtered at
  the base table and aggregates over them are computed over visible rows.

`havn pii [schema.table]` lists classified columns (source, origin, masking),
declassifications and inherited row policies. `havn validate` and `havn check`
warn about a classified column without masking in `governance.pii_schemas`
(default `gold`), an exposure, or a table an export script reads; about models
whose governed readers see no rows; and about untraceable lineage.

Declassification is a model author's statement. Editors write models, so an
editor can declassify; declassifications are listed by `havn pii` for review.

## Governed Python

A script or notebook run from the web UI or API by a user that masking or row
policies apply to runs in a **separate process**. Its `db` is a proxy: each
statement goes to the server over an authenticated local socket (JSON plus
Arrow frames, never pickle) and is executed there for that user:

- reads are governed; `CREATE TABLE ... AS`, `INSERT ... SELECT` and `COPY ... TO`
  write what the user may read (masked, filtered);
- writes their role allows work as before (ingest into `landing`, etc.);
- DataFrames referenced in SQL (`SELECT * FROM df`) are found in the caller's
  scope and shipped as Arrow, so replacement scans keep working;
  `db.register`, `db.sql(...).df()`, `fetchall/fetchone/fetchdf/arrow/pl`,
  `executemany`, `read_csv/read_parquet` relations are supported;
- refused: macros, functions and secrets, PRAGMA/CALL, USE, SET VARIABLE and
  most settings (credentials for remote readers are allowed), prepared
  statements, EXPORT/IMPORT DATABASE, ATTACH except postgres/mysql/sqlite,
  INSTALL/LOAD from a path, and any path naming the warehouse, its WAL, the
  folder it spills to, `.havn/` (Pipeline Rewind snapshots), `_backups/` or
  `.env`.

Inside the child an audit hook blocks `import duckdb`, ctypes calls, process
creation, and opening the warehouse, WAL, snapshots, backups or `.env` through
Python file APIs. The hard timeout, idle timeout, stdout capture and circuit
breaker apply as for in-process scripts; a timed-out child is killed (no
orphans).

The child starts without what the server itself signs in with: the token of
the language model (`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` and the
keys of the other providers), `HAVN_SETUP_CODE` and havn's own tokens
(`HAVN_TOKEN`, `HAVN_AGENT_TOKEN`, `HAVN_WEBHOOK_SECRET`, `HAVN_METRICS_TOKEN`,
`HAVN_FLIGHT_TOKEN`). The other variables from `.env` are there, so a script
that needs a key of its own reads it under another name. It cannot read the
environment of the server from `/proc` either.

On Linux (kernel 5.13 or later, with Landlock switched on) the child seals
itself before any of the user's code runs. From then on the kernel refuses it
every read of the warehouse, its WAL, the folder DuckDB spills to
(`<warehouse>.tmp/`), `.havn/`, `_backups/` and `.env`, whatever code asks:
Python, a native library, a hard link or a renamed copy.
It also refuses reading the memory of the server and `/proc/<pid>` of any
other process, and from kernel 6.12 signals to other processes. The seal has
one cost. A file the script makes directly in the folder that holds the
warehouse, in a new folder there, or in the place of a file that was there
(a save by writing a new file and renaming it), can be written and not read
back in the same run; the error says so. Folders that were there when the run
started (`output/`, `data/`, the temporary folder) work as before, so a script
that keeps its files in a folder of its own is not affected after its first
run. A notebook kernel is sealed when it starts: if a file at the top of the
project is replaced while it runs, restart the kernel to read the new one.

A file that a masked table was loaded from holds the same values, so a governed
script and `/v1/sql` cannot read it, and the file API neither shows nor moves
it. havn knows such a file from the scripts in `ingest/`: one that names the
table, or a table it was made from, and the file, a folder or a pattern. A name
a script puts together from parts it reads elsewhere is not seen. While a script
is governed, a file it makes in the folder of such a file cannot be read back in
the same run, as in the folder of the warehouse.

Notebook code cells run in a per-user, per-notebook governed kernel (idle
kernels stop after 30 minutes); SQL and ingest cells run governed on the
server. A governed user's notebook outputs are not saved into the `.dpnb`
file, and saved outputs are withheld from governed users opening it.

Not governed (in-process, as the system): CLI runs, scheduled jobs, the file
watcher, and runs by admins or by users no policy applies to. Jobs started
from the UI or API run their script steps as the user who started them.

```yaml
governance:
  python: subprocess      # or: refuse (governed users cannot run Python)
  isolation: best_effort  # or: strict (refuse where the OS cannot isolate the file)
  pii_schemas: [gold]
```

These are the default values. `pii_schemas` lists the schemas where `havn validate`
warns about personal data without a masking policy. Any other value for `python` or
`isolation` is an error, and as long as `project.yml` cannot be read, no governed user
can run Python.

### Residual risk (read this)

- **Linux** with Landlock: the kernel keeps the warehouse, WAL, snapshots,
  backups and `.env` from the child (above). `isolation: strict` lets
  governed Python run there. **Windows**: the server holds the warehouse file
  and its WAL with an exclusive lock; the child cannot open either at the OS
  level (checked at startup). **macOS, and Linux without Landlock** (a kernel
  before 5.13, or a container runtime that filters the Landlock system
  calls): the child runs as the same OS user and could read the file with
  native code; the audit hook stops Python-level access only. The run log
  says so; `isolation: strict` refuses governed Python there.
- Without the seal, native code in already-loaded extensions (e.g.
  `pyarrow.parquet.read_table` on a Pipeline Rewind snapshot file in
  `.havn/`, or a backup copy) is not seen by the audit hook. On Windows and
  macOS keep snapshots and backups out of reach of governed users if that
  matters, or set `governance.python: refuse`.
- The seal is on reading. A governed child can still write where the OS user
  of the server can; the audit hook refuses writes to the protected paths
  from Python, and the kernel does not.
- The network is outside all of this. A script, a connector or a live source
  makes its requests from the machine the server runs on, and reaches what
  that machine reaches: other services on the same host or private network,
  and a cloud provider's metadata address. Every such request needs the
  `write` or `execute` permission, so a viewer cannot cause one, and an
  address filter inside the server would not hold against someone who may run
  Python on it. Where editors are not trusted with the network around the
  server, restrict it there: run havn in a container or on a host whose
  outgoing traffic to private ranges (10.0.0.0/8, 172.16.0.0/12,
  192.168.0.0/16, 100.64.0.0/10) and to 169.254.0.0/16 is refused.
- An editor no mask or row policy applies to runs Python inside the server
  process, with everything the server has. Roles separate people who work in
  one warehouse; they are not a wall between tenants. Give each tenant a
  server and a container of its own.
- Python files in `macros/` run inside the server process. An editor who can
  write them can run code as the server.
- Model authors (editors) are trusted with what their models compute:
  declassification (not by one who [cannot run Python](auth.md#roles) and sees
  the column masked), and SQL that hides a dependency from lineage (a model
  whose lineage cannot be traced is refused to governed readers when it reads
  masked columns, but row inheritance relies on its recorded reads).
- Scheduled jobs run as the system; anyone who can edit job files and scripts
  can schedule code that runs unrestricted. An editor who should not is given
  "Cannot run Python".
- Lines a script prints are visible in run history and the pipeline event
  stream to readers, as before.
- Other closed paths: raw warehouse export (`/v1/export/duckdb`) and the AI
  agent sidebar are refused to governed users (an administrator keeps the
  sidebar when only a mask set in the simple view applies; what it reads through
  havn is masked, and [Ask](ask.md#what-the-agent-can-see) says why the others
  are still refused); `/v1/sql` results are visible
  only to the user who ran them; diff samples, assertion details and
  collaboration history from other users are withheld from governed users.

## Read-only queries: what the gate enforces and what it does not

Every read surface (`/api/query` and its CSV export, EXPLAIN ANALYZE and
profile, collaboration sessions, dashboards, published links, reports, the
semantic layer, `havn ask`, the MCP server) runs SQL through one gate
(`engine/sql_safety.py`, `engine/sql_functions.py`) and then executes it in a
read-only guard (`governed_query.read_only_execution`):

- one statement; no writes, also not inside a CTE or subquery;
- table functions only from a fixed allowlist (`range`, `generate_series`,
  `unnest`, `json_each`, the catalog listings) or project table macros whose
  body passes the same check; scalar functions with side effects or file,
  network or settings access are refused; every function DuckDB ships is
  classified, and a test fails when a DuckDB release adds one;
- a function or type the connection's catalog does not already have is
  refused, so a query cannot make DuckDB download and load an extension;
- settings (`duckdb_settings()`, `current_setting()`, `SHOW <setting>`),
  attached database paths and the layout of `_havn` tables are admin-only;
  DuckDB secrets and logs are never readable through a query;
- the query runs in a `READ ONLY` transaction with Python replacement scans
  off.

What DuckDB cannot enforce per connection, and therefore relies on the gate
alone: `enable_external_access`, `allowed_directories`, `lock_configuration`
and `autoinstall_known_extensions` / `autoload_known_extensions` apply to the
whole database instance, and the server's read cursors share that instance
with pipeline runs and connectors that must read files and load extensions.
havn leaves them at DuckDB's defaults.

Known gaps operators should be aware of:

- **`havn flight`** (the Arrow Flight SQL server) runs the SQL it receives
  as-is, with no read-only gate and no governance, behind one shared token.
  Treat that token as admin access to the warehouse, and do not expose the
  Flight port to people who should only read.
- **Python macros run when they are called.** A `@macro` or `@table_macro`
  function is ordinary Python in the server process. Anyone who can run a
  query, a viewer included, runs it by calling it, with whatever it does
  (reading files, calling out over the network). The gate checks the SQL
  body of a table macro, not the Python behind its UDF. Only put functions
  in `macros/` that are safe for every reader to call.
- The lists DuckDB keeps of itself (`SHOW ALL TABLES`, `DESCRIBE`,
  `duckdb_tables()`, `duckdb_columns()`, `information_schema`, `pg_catalog`,
  `sqlite_master`) leave `_havn` out for everybody but admins. A statement
  sqlglot cannot parse is passed on as it is when it names no governed
  table, so an unusual spelling of a listing can still name `_havn` tables
  and columns. They are the same in every havn install, and no row of them
  is read that way.
