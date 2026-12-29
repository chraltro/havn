# Data Masking

A masking policy hides the values of a column from the people who should not see them. It names a table, a column, a method, and the roles that still see the real values. Everybody else gets the masked value, in every query, table preview, dashboard and export.

Masking needs [sign-in](auth.md) to be useful: havn has to know who is asking. It protects data from viewers, and from an editor who [cannot run Python](auth.md#roles). Any other editor can read everything, masked or not, since Python that a schedule starts runs as the system. An admin manages the policies.

## Adding a Policy

### In the Web UI

Open **Masking** under **Settings** and add a policy: choose the table, the column, the method and the exempted roles. The page lists all policies, and you can edit or delete them there.

### On the Command Line

```bash
havn mask add --schema gold --table customers --column email --method email
havn mask add --schema gold --table customers --column phone --method partial --show-last 4
havn mask list
havn mask remove --id <policy_id>      # the full id
```

`havn mask list` shortens the ids. `SHOW MASKING POLICIES` on the **Query** page shows them in full.

### With SQL

On the **Query** page:

```sql
CREATE MASKING POLICY ON gold.customers.email METHOD hash
CREATE MASKING POLICY ON gold.customers.ssn METHOD redact EXEMPT admin,editor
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

A model saved by somebody who sees a column masked follows the same rule: it may not filter, sort or join on the column, however it is named on the way there, since a model is built on the real values and the rows that are left would tell. The same holds for a check (`@assert`, a contract) that asks for the value, and for a change that makes a column masked in a model that filters on it. Somebody who sees the column can save the model.

## How It Is Applied

The values are masked where the table is read. Before a query runs, havn puts a subquery in place of every table that has a masked column, and the subquery gives the masked values. The rest of the query only has those, whatever it says and however it names the column. A query that havn cannot follow is refused when it names a table with masked columns.

An empty value stays empty. `rowid` cannot be used on a table with masked columns. When the column's type is an `ENUM`, which lists its values, those who see it masked cannot ask about types in SQL either.

Masking follows the data. If `gold.customer_list` takes its email column from a masked column in `silver.customers`, it is masked as well, without a policy of its own. [Governance](governance.md) explains how, how to stop it for a column, and how to hide whole rows. A table is refused when havn cannot tell which of its columns were made from a masked one, for instance when a Python model made it.

Commands, jobs and schedules run as the system and see the real values.

A coding agent is never exempt. The assistant in the sidebar and the [MCP server](mcp.md) read every masked column masked, also when an administrator uses them. On Linux the sidebar's shell cannot open the warehouse file, its copies or `.env` either; [In the agent sidebar](ask.md#what-the-agent-can-see) says what cannot be closed.

When somebody turns a column off for the language model in the [simple view](simple-view.md#a-hidden-column-is-masked-in-the-engineer-view), havn makes a policy for it. The page marks it with "Set in the simple view", and `origin` is `simple_view` in the API. You can change its method and roles. If you delete it, the simple view asks about the column again.

A load does the same for a new column that looks like pay, absence, health, a birth number or a bank account: an uploaded file, a database import, a sync, or a script in `ingest/`. Only administrators read it until one of them deletes or changes the policy. A policy that was deleted is not made again by the next load. A project without accounts holds nothing back.

The policies are stored in `_havn.masking_policies` in the warehouse, so each environment has its own.

## Related Pages

- [Authentication](auth.md): users, roles and tokens
- [Governance](governance.md): row policies, classification of personal data, governed Python
- [Dashboards and Sharing](dashboards-sharing.md): who a shared dashboard shows data as
- [Power BI, Tableau and Excel](bi-tools.md): masks and row policies hold for outside tools too
