# Simple View

The simple view is a second front end for the same workspace, at `/simple`.
It is for people who do not write SQL. You connect a data source, say what you
want to know, and get a number that has been checked against the source, one
full-screen step at a time.

What it builds is ordinary project content: a connector script in `ingest/`,
models in `transform/`, a metric in `metrics/`, a job in `orchestration/`. Open
the engineer view and it is all there, in the DAG and in the run history. The
only file of its own is the answer, `simple/answers/<slug>.yml`, which records
the question, how it was calculated, and how it was checked.

It is off by default.

## Turn it on

```yaml
# project.yml
simple_view:
  enabled: true
  default_view: simple      # simple | engineer: where "/" sends a browser with no stored choice
  locale: nb                # nb | en
```

```bash
havn serve --auth --schedule
```

`--schedule` matters: without it, the refresh a user picks is saved as a job but
never runs on its own. Schedules follow the workspace's timezone.

| Key | Default | Meaning |
|-----|---------|---------|
| `simple_view.enabled` | `false` | Off: `/simple` says it is turned off, and its API answers 404 |
| `simple_view.default_view` | `engineer` | Where `/` goes until the user picks a view |
| `simple_view.locale` | `nb` | Language of the steps |

To try it without data of your own, pick the sample company as the source. It
is 24 months of invented invoices and ledger postings for a Norwegian company.

## Connect Tripletex

Pick Tripletex as the source. The form shows how to create an API token in
Tripletex and asks for it, and for the first date to load. havn then loads
customers, outgoing invoices, the chart of accounts and the ledger postings
dated from that day until today.

- The user who creates the token must see every voucher in Tripletex, payroll
  included. Tripletex leaves out what a user may not see without saying so,
  which would make totals too low, so havn checks this and refuses the token.
- havn only reads. It stores the token in `.env`.
- Unpaid amounts on invoices in another currency are converted at the invoice's
  own rate.
- Historical project invoices are left out: they were sent before the company
  used Tripletex and are not in its ledger.
- Revenue is compared with accounts 3000 to 3999. Income posted there without
  an invoice, such as cash sales, makes the check fail, and the answer is then
  not shown.
- A single day with more than 10,000 postings or invoices, or a company with more
  than 10,000 customers, is more than Tripletex returns for one request. The
  load then stops with an error.

The last step and the sources page name the company, with its organisation
number. The language model is not told. Connecting again with a login for another
company stops and asks before anything is replaced.

An accounting office can use its own token. When the token opens the books of
several companies, a step asks which one to load. A project holds one. havn
lists the clients with `GET /company/>withLoginAccess` and logs in with the
client's id as the user name (`company_id` in the engineer view and with
`havn connect`).

A commercial integration with a consumer token and an employee token, or a
Tripletex test account, is set up from the engineer view or with
`havn connect tripletex --set auth_mode=consumer_token --set environment=test`.

The connector is built from Tripletex's API document (version 2.75.25) and its
developer pages, and has not yet been run against a real account, neither for a
company's own token nor for an accounting office's.

### Demonstrate without an account

Whoever runs havn can set `HAVN_TRIPLETEX_URL` in the environment of
`havn serve` to the address of a server that stands in for Tripletex, for
example `http://tripletex-mock:8080/v2`. Every request then goes there, token
included, from the wizard and from every later load. Plain http is accepted for
this machine and for a host name without dots, such as a container on the same
network; anything else must be https. The token step, the last step and the
sources page then say "Test server, not Tripletex".

The variable has to be in the server's own environment: it is not read from a
project's `.env`, and no form or API call sets it. A source connected this way
stops loading, with an error, when the variable is gone. It does not turn to
Tripletex.

## Spreadsheets

"Regneark (Excel eller CSV)" / "Spreadsheet (Excel or CSV)" takes a file from
the browser: `.xlsx`, or CSV with any common separator, in UTF-8 or
Windows-1252, up to 20 MB, 200,000 rows and 200 columns. The old `.xls` format
and files with a password are refused.

Before anything is loaded, a step shows the first rows and what each column was
taken for: text, number or date. Each can be changed or left out, and the step
says how many values would be lost. havn finds the row with the headers, also
under a title, and it can be picked by hand.

- `1 234,50`, `(100)`, `45,00-`, `kr 12,-` and `25 %` are numbers. An amount with
  decimals becomes `DECIMAL`, 25 % becomes 0.25.
- Organisation numbers, phone numbers, bank accounts, order numbers and anything
  with leading zeros stay text.
- `31.12.2026` and the other usual ways to write a date become `DATE`, or
  `TIMESTAMP` when there is a time of day.
- A last row that starts with "Sum" or "Total" is left out.

A project can have many spreadsheets. Each has the name the user gives it, a
table `landing.sheet_<name>`, a view `bronze.sheet_<name>` and its own ingest
script. Column names are made safe for SQL (`Beløp eks. mva` is
`belop_eks_mva`), and the original header is kept as the column's description.

"Last opp ny fil" / "Upload a new file" on the sources page replaces the rows of
one spreadsheet and builds what reads it again. Columns are matched by header,
so they may move. A file that lacks a column something is built on is refused.

The files are kept in `.havn/wizard/files/` in the project, under names the
server makes. When a column holds customer names or organisation numbers and
accounts are connected, the last step says how many of them the accounts know.
That is counted on the server and not told to the language model.

`.xlsx` files are read with Python's standard library, so formulas are read as
the values Excel last saved. Merged cells have their value in the first cell.

## One connection per source

Apart from spreadsheets, each source loads into its own fixed tables, so a project has one connection to
it. Connecting the same source again replaces the connection: the next load
brings in the new account's data, and the answers already saved are then about
that data. The form says so first. The old login stays in use until the new one
has loaded. A connection made in the engineer view is
left alone, and has to be changed there.

A project also has one set of accounts at a time. Picking Tripletex while the
sample company is connected offers to remove the sample company first.

## Disconnect a source

"Koble fra" / "Disconnect" on the sources page removes what connecting the
source made: its landing tables, login, ingest script, connection, update job
and column choices, and the models and metrics the wizard wrote on top of it.
Answers that read the source go too, and the confirm step names them. It needs
the same permissions as connecting.

What someone made or changed in the engineer view stays, and so does a model of
the wizard's that such a model reads. The confirm step lists what stops working.
If the ingest script itself was changed, the source has to be disconnected in
the engineer view. For a source connected with 0.5.0, which kept no record of
its script, a copy is left in `.havn/wizard/removed/`.

## Tables loaded some other way

A question can also read landing and bronze tables that a script or an engineer
made. The language model is told that such a table exists and what its columns
are called, and nothing about a column until someone has chosen to show it. The
sources page lists these tables under "Andre tabeller" / "Other tables" with the
same choice, and the question page says when a table has columns nobody has
decided on. A column that appears in a source later shows up there too.

## Who can do what

| Action | Permissions |
|--------|-------------|
| See the front page, an answer, and the rows behind a number | `read` |
| Refresh an answer now | `execute` |
| Ask a new question | `write`, `execute` |
| Connect or disconnect a source | `write`, `execute`, `manage_secrets`, `manage_users` |
| Change what the language model may see | `manage_users` |

Answers and the rows behind them are read as the signed-in user, so masking and
row policies apply here as they do everywhere else. The checks add up every
row, so someone a policy limits on a table behind the answer sees which checks
there are and how they went, without the figures.

### Keep a user in the simple view

Connecting a source needs an admin, and an admin can also open the engineer
view, where scripts run as code on the server. To let someone connect sources
without that, give them the attribute `simple_only`: under Settings, Users,
Attributes, add `simple_only` with the value `true`, or

```bash
curl -X PUT http://localhost:3000/api/users/kari/attributes \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"attributes": {"simple_only": true}}'
```

The request replaces all of the user's attributes, so include the ones to keep.

The server then answers that user on the simple view and its API, and refuses
every other request with 403, the assistant's connection included. They cannot
remove the attribute themselves. The change applies to sessions already signed
in. Things to know:

- The lock needs `havn serve --auth`. Without it there are no users to lock.
- It covers the web server. Flight SQL, if you turn it on, is a separate port
  that still accepts the user's token for reading. So is the socket for shared
  editing sessions, for someone who knows a session's id.

## How an answer is checked

An answer is shown only after these checks have run on the real tables:

1. **It has rows.** The answer query returns at least one, and no number is
   empty on every one of them.
2. **Each sum matches the rows behind it.** The 5 largest rows and 20 more are
   recomputed from the underlying records. The tolerance is 0.005. A figure
   that cannot be rebuilt from single rows, such as a ratio of two sums, is
   marked "not checked row by row".
3. **The total matches a control.** A control reads one source table, with no
   join, so it cannot share a faulty join with the models. For revenue it is
   the ledger's revenue accounts.

The second and third check are about the answer's first number, the one shown
large. A further number in the same table is marked "not checked against the
source".

If the first or second check fails, the build is undone and the user is told. A
plan the language model wrote gets one attempt at repair first. A control that
differs is shown on the answer with both numbers and the difference; a control
marked `strict` undoes the build instead. The user confirms the result before it
is saved.

Saying that a result is wrong keeps it until a new plan has been approved, and
the new build then replaces it. Cancelling removes it. Files another answer or
another model has come to use stay, and so does a file someone has edited.

"Check again" on an answer runs the same checks on the tables as they are now.

## The language model

The three ready questions need no language model. Neither does connecting the
sample company, or refreshing and checking an answer. A model is used for four
things:

| Purpose | When | Model |
|---------|------|-------|
| `route_source` | The user types where the data is, instead of picking | router |
| `route_question` | The user types a question, instead of picking | router |
| `build_plan` | No ready question fits, or the user asked for a change | builder |
| `repair_plan` | A plan the model wrote failed a check | builder |

The model answers with JSON that is checked against a schema. It may propose
SQL models and metric definitions, which go through a
[verified change set](ask.md) before they are applied. It cannot propose
Python, and it cannot change a file or replace a table that already exists.
Settings beyond `materialized` and `schema`, reads of files, settings, the
catalog or `_havn`, and subqueries in assertions and metrics are refused. So is
SQL that DuckDB and havn's lineage would read differently, because masking
follows the lineage.

```yaml
# project.yml
ai:
  provider: agent           # agent = Claude Code CLI, anthropic = API key
  wizard:
    router_model: claude-haiku-5-5
    builder_model: claude-opus-5-5
    router_timeout: 60
    builder_timeout: 300
    builder_max_tokens: 12000
    max_repair_rounds: 1
    sample_rows: 5
    monthly_token_cap: 0    # 0 = no cap
```

`monthly_token_cap` counts the wizard's input and output tokens over the
calendar month. At the cap, typed questions stop working until the next month;
the ready questions, refreshes and existing answers carry on.

## What the language model sees

Whatever is listed here goes to the provider set under `ai:`. With a hosted
provider, it leaves the machine.

**Always sent:** the text the user typed, the names of sources, tables, columns,
models and metrics, and row counts. Column names are sent for hidden columns
too. A repair also sends the plan the model wrote and the names and outcomes of
the checks it failed.

**For a column marked visible:** its type, share of empty values, number of
distinct values, up to `sample_rows` example values with text cut to 80
characters, and the lowest and highest value if it is a number or a date.

**For a hidden column:** its type, share of empty values and number of distinct
values. No value from it.

**Never sent:** the rows of an answer, the rows behind a number, passwords and
API keys.

The rules behind that:

- A column is hidden until someone has decided otherwise. A column that turns up
  in the source later is hidden until someone looks at it.
- After a source is loaded, the user sees every column with a suggestion, and
  decides. Columns that look like personal data are suggested hidden: names,
  contact details, addresses, national identity numbers, bank accounts, and
  free text. The suggestion is made by plain code on the server.
- `name` on a customer table is suggested hidden, because a customer can be a
  person. `name` on a table of products, accounts or organisations is not.
- Example rows are read as the role `ai`. Masking policies apply to that role,
  so a masked column is masked for the model even when it is marked visible.
- Database errors can quote a value. Quoted text that is not a known name, and
  any run of six or more digits, is removed before an error is sent. Of an error
  raised while reading rows, only its kind is sent.
- Every call is recorded in `_havn.ai_calls`: when, who, which model, how many
  tokens, and which visible columns had values in it. The prompt itself is
  stored only as a hash.

Hidden concerns the language model only. Hidden columns are still loaded, and
can be used in an answer. To hide a column from people, use a
[masking policy](masking.md). Each source's choices can be changed later under
**Data sources**.

## The registry

The registry is a directory that holds what the simple view has learned:

```
playbooks/              ready questions, offered to every workspace that has the data for them
inbox/playbooks/        candidates, offered to nobody
inbox/requests.jsonl    sources and questions it could not handle
```

It is at `.havn/registry` in the project. Set `HAVN_REGISTRY_DIR` to share one
directory between workspaces.

When a user confirms an answer the model built, its plan is saved as a
candidate. Nothing makes a candidate available on its own. A person reads it and
approves it; from then on it is a ready question in every workspace that uses
the registry and has the data for it. It is checked the same way each time and
costs no tokens.

```bash
havn registry list                    # candidates, approved questions, requests
havn registry show <id>               # everything approving it would share
havn registry approve <id>            # refused while there is something to review
havn registry approve <id> --reviewed # you have read the values it names
havn registry reject <id>             # delete the candidate
```

Approval also checks that the plan builds from the tables it names and nothing
else. A plan that reads a model from an earlier answer carries that model along.

A candidate holds the plan, the tables and columns it needs, the question as it
was typed, and a `review` list. The list names every text literal and every
number of five digits or more in the plan, since any of them could be one
customer's data. Read it, and the question, before you share the file. Rows,
sample values, secrets, and workspace and user names are not in the file.

`requests.jsonl` holds the text users typed when a source was not supported or a
question ended in a problem. Quoted text and long numbers are removed, but
anything else the user wrote is kept.
