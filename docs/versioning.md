# Versioning

havn can keep earlier states of your tables in four ways. They answer different questions:

| | What it keeps | When it is made | Command |
|---|---|---|---|
| **Rewind** | The data of each model, for a week | After every build | `havn rewind` |
| **Version** | The data of all tables | When you ask, and before a restore, a deploy or a merge | `havn version` |
| **Snapshot** | Only counts, columns and file hashes, to compare with | When you ask | `havn snapshot` |
| **Backup** | A copy of the whole database file | When you ask | `havn backup` |

To take back one bad build, use Rewind. Before something risky, make a version. For protection against a lost disk, make a backup and copy it to another machine.

Snapshot models (`@config materialized=snapshot`) are something else: they keep the history of each row inside one table. See [Transforms](transforms.md#snapshot-models-scd2).

## Rewind

When a model has been built, havn writes its data to a Parquet file in `.havn/snapshots/`. If the data is the same as last time, no new file is written. This happens for every run that builds models: `havn transform`, the web UI, streams, jobs (also at night), the file watcher, a branch build, a deploy to the project's own warehouse, and an agent through MCP. [Live models](live-models.md) are not recorded, since they change all the time. Nor are tables an ingest script loads: go back to a [backup](#backups) for those.

### In the Web UI

Open **Data > DAG** and click **Rewind**. A line with one dot per run appears: green for a run that succeeded, red for one that failed. Click a dot, and the graph shows how many rows each model had after that run, and how many more or fewer than the run before. An orange mark shows that the columns changed.

Click a model to see its size, its row count over time and some sample rows. **Restore to this point** puts the data from that run back in the table and builds every model that reads it again. The current data is not saved first, but its last build is in the timeline as long as it has not expired. "Expired" means that the file is deleted and only the numbers are left.

A model that is a view holds no data of its own. Restoring it puts the rows from that run in a table in its place, until the model is built again: the next `havn transform` makes it a view.

havn 0.5.0 and earlier did not compare every column before it recorded a build as unchanged. Such a run cannot be restored or sampled. The message names the run whose data was kept, and that run can be restored.

A restore does not change the SQL file, so the next build would give the same rows as before. The table is therefore **held**: jobs, runs and forced builds leave it as it is, and build what reads from it. Correct the model, and press **Release** on Home or in the DAG, or run `havn release gold.orders`. The next build then writes the table. Untick **Keep it like this until I release it** (`--no-hold`) to restore only until the next build. The question before a restore names the job that builds the model next.

### On the Command Line

```bash
havn rewind runs                                       # recent runs
havn rewind gold.orders                                # the versions of one table
havn rewind snapshot --run <run_id>                    # what a run built
havn rewind sample --run <run_id> --model gold.orders  # some rows from it
havn rewind gc                                         # delete expired files now
```

The checks of the table run again on the rows that were put back, so a red mark says how the table is now. `havn restore gold.orders --run <run_id>` puts the rows back and holds the table. The web UI and the API can do the same.

### Settings

```yaml
# project.yml
rewind:
  enabled: true
  retention: 7d          # or 24h
  max_storage: 10        # in GB; the oldest files go first
  dedup: true            # do not write the same data twice
  exclude: [silver.scratch]
```

These are the defaults, except that there is no storage limit and nothing is excluded. Old files are deleted after each build.

The files hold your data, so they must not be committed. The `.gitignore` that `havn init` writes covers them. For a project that was made with an older version, `havn serve` adds the missing lines to `.havn/.gitignore`. A file that git already tracks stays tracked: take it out with `git rm --cached -r .havn/snapshots`.

### API

| Endpoint | Role | Purpose |
|----------|------|---------|
| `GET /api/rewind/runs` | any | Runs |
| `GET /api/rewind/snapshots`, `GET /api/rewind/snapshots/{run_id}` | any | What was recorded, for all runs or one |
| `GET /api/rewind/sample/{run_id}/{model_name}` | any | Sample rows |
| `GET /api/rewind/downstream/{model_name}` | any | The models a restore would build again |
| `POST /api/rewind/restore` | editor | Body: `{"run_id": "...", "model_name": "gold.orders", "cascade": true}`. With `cascade: false` only the table itself changes. |
| `POST /api/rewind/gc` | editor | Delete expired files |

## Versions

A version is a copy of all tables as Parquet files, in a folder of its own under `_snapshots/`. Views are not included.

```bash
havn version create --desc "Before migration"
havn version list
havn version diff --from v1-20260115-060000                          # compared with now
havn version diff --from v1-20260115-060000 --id v2-20260116-060000  # compared with another
havn version timeline --table gold.customers                         # one table in all versions
havn version restore --id v1-20260115-060000
havn version cleanup --keep 10
```

havn also makes one before it restores a version, before it merges a [pull request](pull-requests.md), and, for the models it will build, before a [deploy](environments.md).

A restore replaces every table in the version. Tables that were created later stay. There is no way to restore only some of the tables; use Rewind for one model. The columns come back with the types they had. In a version made with havn 0.5.0 or earlier, very large whole numbers (type `HUGEINT`, which is what `SUM` of whole numbers gives) are rounded to 15 or so digits, because Parquet has no type for them.

`havn version diff` compares the number of rows and the columns, not the values. A table with changed values and the same number of rows is not listed.

| Endpoint | Role | Purpose |
|----------|------|---------|
| `GET /api/versions` | any | All versions |
| `POST /api/versions` | editor | Make one |
| `GET /api/versions/{version_id}` | any | Tables, rows and columns in one version |
| `GET /api/versions/{from_version}/diff?to_version=...` | any | Compare. Without `to_version`, with the current state |
| `GET /api/versions/timeline/{table_name}` | any | One table in all versions |
| `POST /api/versions/{version_id}/restore` | editor | Restore all tables |

## Earlier Versions of a File

The sections above are about data. The files of the project, such as models, jobs and `project.yml`, have versions of their own, and they need no git.

Each time a file is saved, moved, renamed in or deleted from the web UI, havn keeps the text with who saved it and when. If something else had changed the file since, that text is kept first. Press **Versions** above the file in the **Editor** to see the list, compare one with what is in the editor, and press **Put this back**. That is a save like any other, so the text you replaced is in the list too. Where the project uses git, the commits that changed the file stand in the same list.

- 50 versions of each file are kept in `.havn/versions/`. When there are more, the first one and the newest 15 stay, and of the rest those that were saved closest to the next one go first.
- `.env`, other files with a leading dot, keys, and files named `secrets` or `credentials` are never kept. A text that holds a password or a token is listed, but not kept.
- A deleted file: make a new one with the same name, and **Versions** shows what the old one held.

## Snapshots

A snapshot remembers the hash of every file in `transform/`, `ingest/`, `export/` and of `project.yml`, and the number of rows and the columns of every table. It holds no data, so it can only be compared with, not restored.

```bash
havn snapshot create before-refactor     # without a name, havn makes one
havn diff --snapshot before-refactor
havn snapshot list
havn snapshot delete before-refactor
```

```
Snapshot: before-refactor
Created: 2026-01-15 06:00:00

File changes:
  + transform/gold/new_model.sql
  ~ transform/silver/dim_customer.sql

Table Changes
  Table                    Status     Before Rows   After Rows
  gold.new_model           added                         1,234
  silver.dim_customer      modified         5,000        5,432
```

## What Would Change If I Build Now?

`havn diff` runs the SQL of your models and compares the result with the tables, without writing anything:

```bash
havn diff                      # every model
havn diff gold.customers       # one model
havn diff --target gold        # one schema
havn diff --against main       # models whose files differ from a git branch
havn diff --rows               # with sample rows; --full for all of them
```

```
  Model                    Before   After   Added   Removed   Modified   Schema
  gold.customer_summary     5,000   5,432    +432         0          0     --
  silver.dim_customer       3,200   3,200       0         0         15     --
```

To tell a changed row from one that was removed and another that was added, havn needs to know the key. Put it in the SQL file:

```sql
-- havn:primary_key = customer_id
```

**Observe > Diff** shows the same in the web UI, and `POST /api/diff` returns it. For the difference between a branch and its base, see [Branches](branches.md).

## Backups

```bash
havn backup                    # writes to _backups/ and checks the copy
havn backup --keep 10          # and deletes all but the ten newest
havn backup-list
havn backup-verify <path>
havn backup-restore <path>     # stop havn serve first
```

Backups are full copies of the DuckDB file as of one moment, checked against the warehouse's row counts, for example `_backups/warehouse-20250115_060000_000000.duckdb`. With `havn serve` running, the server takes the backup; see the [CLI Reference](cli-reference.md#havn-backup). The SHA-256 sum of each is in `_backups/manifest.json`. `havn backup-restore` checks the file before it replaces the warehouse, and puts the whole file back. The **Home** page shows when the last backup was made, and has a button to take one now. So has **Settings > Backups**, with the list of them.

### Go back to one from the page

An administrator can go back to a backup under **Settings > Backups** while the server runs. Every table becomes what it was when the backup was taken, for everybody.

- **What stays as it is now:** people and their passwords, masks and row policies, dashboards, answers, reports, and the list of runs. Somebody you have removed since does not get back in, and a column you have masked since stays masked. The files in the project are not touched either.
- **The state from before is kept.** The warehouse as it is now is backed up first, so you can go forward again the same way.
- **Everybody is told.** A line at the top of every page, in both views, says who did it and from when the tables are. It is also in the list of runs and in the audit log, and it is sent to the project's alert channels.
- **It waits for nothing to be running.** While a build, a deploy or a query runs, havn says what it is and changes nothing.

`havn backup-restore` is for when the server does not start. It puts the whole file back, people and masks as well.

### Every night

`havn serve` takes a backup every night at 03:30 and keeps the last seven. It needs no scheduler. A night the server was off is made up for ten minutes after it starts. Backups you take yourself are never removed by it. An administrator changes this under **Settings > Backups**, or in `project.yml`:

```yaml
backup:
  nightly: true
  at: "03:30"      # in scheduler.timezone, else the server's time
  keep: 7
```

Before it copies, havn checks that the disk has room for the copy and as much again (at least 500 MB). If not, it skips the night, removes nothing, says so on **Home** and in Settings, and tries again every half hour.

Copy the files to another machine as well: a backup on the same disk goes when the disk goes.

Before a new version of havn changes its own tables in a warehouse, it copies the warehouse to `_backups` and keeps the two newest of these copies. When there is no room for a copy, or it cannot be made, the upgrade goes on and the log says so. A warehouse in DuckLake, or one outside a project, is not copied.

The endpoints are `GET /api/backups`, `GET` and `PUT /api/backup/nightly`, `POST /api/backup`, `POST /api/backup/verify`, `POST /api/backup/restore`, `GET /api/backup/restored` and `POST /api/backup/cleanup`.

## Related Pages

- [Transforms](transforms.md): building models, and snapshot models
- [Pull Requests](pull-requests.md): a data diff as part of a review
- [Branches](branches.md): a warehouse for each git branch
- [Environments](environments.md): deploying, and rolling back a deploy
