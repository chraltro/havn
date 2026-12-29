# Data Masking

A masking policy hides the values of a column from the people who should not see them. It names a table, a column, a method, and the roles and people that still see the real values. Everybody else gets the masked value, in every query, table preview, dashboard and export.

Masking needs [sign-in](auth.md) to be useful: havn has to know who is asking. It protects data from viewers, and from an editor who [cannot run Python](auth.md#roles). Any other editor can read everything, masked or not, since Python that a schedule starts runs as the system. An admin manages the policies.

## Adding a Policy

### In the Web UI

Open **Masking** under **Settings** and add a policy: choose the table, the column, the method, and the roles and people that are exempt. The page lists all policies with who made them, and you can edit or delete them there. Tick several to change who is exempt from all of them in one go, for instance to let one person see every column with pay.

### On the Command Line

```bash
havn mask add --schema gold --table customers --column email --method email
havn mask add --schema gold --table customers --column phone --method partial --show-last 4
havn mask add --schema gold --table staff --column salary --method null --exempt admin,ida
havn mask list
havn mask exempt --id 4bbd879c,89865146 --exempt admin,ida,ola
havn mask remove --id 4bbd879c
```

`--exempt` takes roles and usernames, or `nobody`. Without it only administrators are exempt. The start of an id is enough, as `havn mask list` prints it.

### In a File

```bash
havn access export            # writes access.yml
havn access apply --dry-run   # says what would change
havn access apply
```

`access.yml` has every mask and every [row policy](governance.md), so that a change to them can be reviewed in Git like any other change. It names tables, columns, roles and people, and holds no values:

```yaml
masks:
- column: gold.staff.salary
  method: 'null'
  exempt:
    roles: [admin]
    people: [ida]
rows:
- table: gold.sales
  filter: region = havn_attr('region')
  applies_to:
    roles: [viewer]
  exempt:
    roles: [admin]
```

The warehouse decides what holds. Nothing reads the file by itself. `havn access apply` lists what it will change and asks first, and then changes all of it or nothing. A mask that is in the warehouse and not in the file is named and left as it is, since the simple view and the loads add masks on their own. `--remove` removes those too. Every entry must say who is exempt: `exempt: {}` is nobody. Each change is written to the [audit log](auth.md).

### With SQL

On the **Query** page:

```sql
CREATE MASKING POLICY ON gold.customers.email METHOD hash
CREATE MASKING POLICY ON gold.customers.ssn METHOD redact EXEMPT admin,ida
SHOW MASKING POLICIES
DROP MASKING POLICY <policy_id>
```

The SQL command knows the methods `hash`, `redact`, `null` and `partial`, and takes no settings for them.

### With the API

```bash
curl -X POST http://localhost:3000/api/masking/policies \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $HAVN_TOKEN" \
  -d '{
    "schema_name": "gold",
    "table_name": "customers",
    "column_name": "phone",
    "method": "partial",
    "method_config": {"show_last": 4},
    "exempted_roles": ["admin"]
  }'
```

| Endpoint | Role | Purpose |
|----------|------|---------|
| `GET /api/masking/methods` | any | The methods with their settings |
| `GET /api/masking/policies` | editor | All policies |
| `GET /api/masking/policies/{policy_id}` | editor | One policy |
| `POST /api/masking/policies` | admin | Add one |
| `PUT /api/masking/policies/{policy_id}` | admin | Change the fields you send |
| `DELETE /api/masking/policies/{policy_id}` | admin | Delete one |

Adding, changing and deleting through the API or the web UI is written to the [audit log](auth.md).

## What a Policy Holds

| Property | Required | Meaning |
|----------|----------|---------|
| `schema_name`, `table_name`, `column_name` | yes | The column |
| `method` | yes | One of the methods below |
| `method_config` | no | Settings of the method |
| `condition_column`, `condition_value` | no | Mask only the rows where this column has this value |
| `exempted_roles` | no | Roles that see the real values. Default: `["admin"]` |
| `exempted_users` | no | Usernames that see the real values, whatever their role |

To mask the email address of customers in one country only:

```json
{
  "schema_name": "gold",
  "table_name": "customers",
  "column_name": "email",
  "method": "redact",
  "condition_column": "country",
  "condition_value": "NO"
}
```

## Methods

| Method | What it gives | Example | Settings |
|--------|---------------|---------|----------|
| `redact` | `***` | `***` | |
| `null` | No value | NULL | |
| `hash` | The first 8 characters of the SHA-256 hash | `855f96e9` | |
| `partial` | The first and last characters, `*` between | `55******4567` | `show_first` (0), `show_last` (0) |
| `truncate` | The first characters and `...` | `Joh...` | `length` (3) |
| `email` | The domain of an email address | `***@company.com` | |
| `phone` | The last characters of a phone number | `***4567` | `show_last` (4) |
| `first_initial` | Initials | `J. S.` | |
| `ip_address` | The first numbers of an IPv4 address | `192.168.x.x` | `keep_octets` (2) |
| `credit_card` | The last digits of a card number | `************1234` | `show_last` (4) |
| `range` | A range around a number | `40000-50000` | `bucket_size` (10000) |
| `noise` | A number close to the real one | 50000 becomes 54669 | `percentage` (10), `seed_key` |
| `date_shift` | A date close to the real one | 2024-03-15 becomes 2024-03-25 | `max_days` (30), `seed_key` |
| `consistent_hash` | A hash with a prefix | `usr_855f96e9` | `prefix`, `length` (8) |

`hash`, `noise`, `date_shift` and `consistent_hash` always give the same result for the same value, as long as the settings are the same. People can therefore still count and group by the column.

Which one to choose:

- `redact` or `null` when nobody needs the column.
- `email`, `phone`, `credit_card` and `partial` when a person has to recognise a record.
- `consistent_hash` when two exports have to be matched on the column outside havn.
- `range` or `noise` for amounts, and `date_shift` for dates, when the statistics matter and single values do not.

A hash of something that is easy to guess, such as a phone number, can be found by trying all of them. Use `redact` for those.

## What Is Refused

A person who sees a column masked cannot use it in `WHERE`, `HAVING`, `ORDER BY` or `JOIN ... ON`. The query is refused with status 403. Otherwise it would be possible to find the real value by asking for one value after the other. This also means that masked columns cannot be joined on, whatever the method. A name the query gives itself is not the column: `SELECT upper(city) AS name ... ORDER BY name` sorts by the city and runs, while `ORDER BY lower(name)` reads the masked column and is refused.

`GROUP BY` on the column alone works, and the groups are those of the real values: a count per customer still has one row per customer, each of them named `***`. This tells how many different values there are and which rows have the same one. It never tells a value. When that is too much to tell, leave the column out of the table people read, or hide the rows with a [row policy](governance.md).

A model saved by somebody who sees a column masked follows the same rule: it may not filter, sort or join on the column, or go through the rows by it in a window such as `row_number() OVER (ORDER BY salary)`, however it is named on the way there, since a model is built on the real values and the rows that are left, or their order, would tell. The same holds for a check (`@assert`, a contract) that asks for the value, and for a change that makes a column masked in a model that filters on it. Somebody who sees the column can save the model.

The order of the rows tells as much as which rows there are. So such a model may not rank, number or split its rows by the column in a window (`row_number() OVER (ORDER BY salary)`), and the same goes for `DISTINCT ON`, `ASOF JOIN` and `LIMIT` after a sort. Sums, averages and counts per another column are saved as before. What a model works out from a masked column, such as `CASE WHEN salary > 900000 THEN 1 END` or `arg_max(name, salary)`, can be saved, and is shown as `***` in every row, the empty ones too. An editor who [cannot run Python](auth.md#roles) has some more limits, since for them the mask is all there is: no `GROUP BY`, `DISTINCT`, `UNION` or `unique_key` on a masked column, no `error()`, and no table in the `_havn` schema. Take the column with `any_value()` and group by an id.

One thing is left. A model that fails to build for some values and not for others, a number that is too large for its type for instance, tells one yes or no for each build. The error itself is not shown to the person.

## How It Is Applied

The values are masked where the table is read. Before a query runs, havn puts a subquery in place of every table that has a masked column, and the subquery gives the masked values. The rest of the query only has those, whatever it says and however it names the column. A query that havn cannot follow is refused when it names a table with masked columns.

An empty value stays empty, except in a column that was worked out from a masked one. `rowid` cannot be used on a table with masked columns. When the column's type is an `ENUM`, which lists its values, those who see it masked cannot ask about types in SQL either.

Masking follows the data. A column made of several masked ones is shown to those who are exempt from all of them. If `gold.customer_list` takes its email column from a masked column in `silver.customers`, it is masked as well, without a policy of its own. [Governance](governance.md) explains how, how to stop it for a column, and how to hide whole rows. A table is refused when havn cannot tell which of its columns were made from a masked one, for instance when a Python model made it.

Commands, jobs and schedules run as the system and see the real values.

A coding agent is never exempt. The assistant in the sidebar and the [MCP server](mcp.md) read every masked column masked, also when an administrator uses them. On Linux the sidebar's shell cannot open the warehouse file, its copies or `.env` either; [In the agent sidebar](ask.md#what-the-agent-can-see) says what cannot be closed.

When somebody turns a column off for the language model in the [simple view](simple-view.md#a-hidden-column-is-masked-in-the-engineer-view), havn makes a policy for it. The page marks it with "Set in the simple view", and `origin` is `simple_view` in the API. You can change its method and roles. If you delete it, the simple view asks about the column again.

Such a policy keeps the values from the language model. People may still need them: a list of who has not paid is of no use without the names. The page therefore says, for each of these policies, whether people see the column on the pages of the simple view, and has a button to hide it there too, or show it. In queries, tables, dashboards in the engineer view, files, links and BI tools only the exempted roles see the values, whatever is chosen. **View as...** on a dashboard opens the page of the simple view as that person gets it. In the API the choice is `people_see`.

A load does the same for a new column that looks like pay, absence, health, a birth number or a bank account: an uploaded file, a database import, a sync, or a script in `ingest/`. Only administrators read it until one of them deletes or changes the policy. A policy that was deleted is not made again by the next load. A project without accounts holds nothing back.

In a table of people with pay, the amounts that the pay can be worked out from are held back too: tax, net pay, pension, and any amount that is the same share of the pay on every row. A date is not pay, whatever it is called. The page and the terminal both name what was held back, and the other new columns of the table that were not.

A file that a masked table was loaded from is marked "holds masked columns" under **Git**. **Stage all** leaves it out, and you can stage it by itself.

The policies are stored in `_havn.masking_policies` in the warehouse, so each environment has its own.

## Related Pages

- [Authentication](auth.md): users, roles and tokens
- [Governance](governance.md): row policies, classification of personal data, governed Python
- [Dashboards and Sharing](dashboards-sharing.md): who a shared dashboard shows data as
- [Power BI, Tableau and Excel](bi-tools.md): masks and row policies hold for outside tools too
