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

The first person to open the page creates the admin account. If others can reach
the address, start the server with a setup code
([Authentication](auth.md#servers-others-can-reach)). When `default_view` is `simple`
and `locale` is `nb`, the pages for signing in and creating that account are in
Norwegian, and the new admin lands in the simple view.

| Key | Default | Meaning |
|-----|---------|---------|
| `simple_view.enabled` | `false` | Off: `/simple` says it is turned off, and its API answers 404 |
| `simple_view.default_view` | `engineer` | Where `/` goes until the user picks a view |
| `simple_view.locale` | `nb` | Language of the steps |

To try it without data of your own, pick the sample company as the source. It
is the books of an invented Norwegian trading company over the last 24 full
months: customers, invoices with the day they were paid, and a ledger with
purchases, payroll, VAT, running costs and the bank. Every voucher balances.
In the latest October the gross margin falls, and the reason is in the second
sample source, the company's webshop: its orders carry the same invoice numbers
as the books. The month the data ends can be fixed with
`HAVN_DEMO_END_MONTH=YYYY-MM`.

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
- A last row is left out when one of its cells is just "Sum", "Total" or "Totalt".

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

Different sources live side by side, each with its own job. Two of the same
kind, such as two accounting systems, do not: both would fill the same shared
tables. Picking Tripletex while the sample company is connected offers to remove
the sample company first.

An answer over two sources is in both their jobs, and each of those jobs loads
both sources before it builds the answer.

## The ready questions

| Question | Needs |
|----------|-------|
| Revenue per month | invoices, ledger |
| Gross profit per month, with the margin in percent | ledger |
| Bank balance per month, and how many months it lasts | ledger with opening balances |
| Overdue per customer, and how many days | invoices |
| The costs that grow the most, last six full months against the same months a year earlier | ledger covering 18 months |
| Revenue per customer per month | invoices, ledger |
| Gross profit per product group and month | webshop orders and invoices |
| Outstanding per customer | invoices |
| Days paid late per customer | invoices with the day they were paid |

A question is offered when the connected sources have the tables and columns it
needs. The sample company and its webshop have them all. Tripletex is not
offered three of them: the connector loads neither opening balances nor the day
an invoice was paid, and no real webshop can be
connected in the simple view yet.

Overdue days are counted to the latest invoice date in the data, not to today,
so the number and the control it is compared with stay the same between two
loads.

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

## The pages

The front page asks "What do you want to know?" first. A typed question starts
at once, and up to four ready questions that have no saved answer yet stand
under the field. Below are the first dashboard or the saved answers, each with
its figure, a small chart, its caveat and whether it is checked. One line says
how many sources there are and when the oldest was loaded. A source that did not
load, or that is a test server, is named in a line of its own.

An answer shows its figure, one or two sentences, the caveat if there is one,
and the chart. One line then says what the checks were made against and how many
agree. A check that failed or was not done is listed above that line, open. The
passed checks, the table, and how the number is calculated (steps, assumptions,
tables read) open on request.

Before a new answer is calculated, a page says what it will contain. How it is
calculated is folded for a ready question and open when a language model wrote
it.

The simple view is light. "Dark" at the bottom of the front page changes that
for this browser, and does not touch the theme of the engineer view. The link to
the engineer view is in the same place. A shared report is always light.

## Dashboards

A dashboard puts saved answers on one page. "Add to a dashboard" on an answer
puts it on the one there is, or asks which when there are several. The rest is
done on the dashboard itself, after "Change": show a tile as a figure, a line,
columns, bars or a table, make it narrow or wide, give it another name, remove
it, and move it by dragging or with the arrow buttons. Every change is saved as
it is made.

- **One period for the whole page**: the last 12 months, this year, last year,
  all, or one month. A tile whose answer has no month in it, or is counted per
  year, says that the period does not reach it. The period is each reader's own
  choice and changes nothing for others.
- **The numbers are the answers' own.** A tile reads the answer's table with the
  answer's metric, narrowed to the period, as the signed-in user. A total over
  several months is worked out from the rows, never by adding up the months, so
  a margin over a year is the year's margin.
- **The change under a figure** compares whole months: a running month is left
  out on both sides, and the tile says so.
- **Checks and age** stand on every tile: that the figure was checked,
  that it was not checked, that a check failed, when the data was last built,
  and that the last refresh failed.

### Make one for me

"Make a dashboard for me" offers ready sets: profitability, money in and out,
webshop and books, sales and customers. The sets the connected sources cover are
shown. The answers a set is missing are built one after the other, each with its
own checks, and refreshed every morning unless the source already has a
schedule. An answer that fails is left out and named, and the rest are kept. No
language model is involved.

You can also describe what you want to follow. The language model then picks
from the saved answers and the ready questions by name, and may suggest two
questions there is no answer to yet. It sees no numbers and writes no SQL. havn
checks the choice against what exists, and nothing is made until you approve it.

### On a big screen

"Show on a big screen" fills the screen with the tiles and nothing else, six at
a time at most. Arrow keys, space or a tap go to the next ones, `D` switches
between light and dark, and Escape ends it. The numbers are read again every
five minutes.

The front page shows the first dashboard, with the answers that are not on it
listed below.

### In the engineer view

It is the same dashboard as in the engineer view, and opens in both. A widget
with SQL of its own shows here as "not checked", and its SQL is changed in the
engineer view. Deleting an answer leaves a tile that says so.

## Who can do what

| Action | Permissions |
|--------|-------------|
| See the front page, an answer, and the rows behind a number | `read` |
| Open a dashboard | `read` |
| Make and change dashboards | `write` |
| Refresh an answer now | `execute` |
| Ask a new question | `write`, `execute` |
| Read a prepared meeting report | `read` |
| Write, prepare, share or delete a meeting report | `write` |
| Have a meeting report drafted on a schedule | `write`, `execute` |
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

On the server, `havn users create kari --password-stdin --attribute simple_only=true`
creates the account with the attribute in place.

The server then answers that user on the simple view and its API, and refuses
every other request with 403, the connections for the assistant and for shared
editing sessions included. A public
link to a dashboard opens for them as it does for anyone; a dashboard link that
needs an account does not. They cannot
remove the attribute themselves. The change applies to sessions already signed
in. Things to know:

- The lock needs `havn serve --auth`. Without it there are no users to lock.
- It covers the web server. Flight SQL, if you turn it on, is a separate port
  that still accepts the user's token for reading.

## How an answer is checked

An answer is shown only after these checks have run on the real tables:

1. **It has rows.** The answer query returns at least one, and no number is
   empty on every one of them.
2. **Each sum matches the rows behind it.** The 5 largest rows and 20 more are
   recomputed from the underlying records. The tolerance is 0.005. A share or
   a margin is recomputed as one sum divided by another over the same records.
   A figure that cannot be rebuilt from single rows, such as a median, is
   marked "not checked row by row".
3. **The total matches a control.** A control reads one source table, with no
   join, so it cannot share a faulty join with the models. For revenue it is
   the ledger's revenue accounts.
4. **The number is possible.** A plan may state limits: a number of days is
   never below 0, a share of a whole is between 0 and 100. When the number as a
   whole or more than half of the rows are outside them, the data usually lacks
   something the calculation needs. If nothing else is wrong the answer is then
   refused, and no attempt is made to repair it. If a refresh makes a saved
   number impossible, the page says so in place of the number. When only a few
   rows are outside, the answer is shown with a warning that names up to three
   of them with their values.
5. **Every part is in the data.** A part of the number that is 0 or empty over
   all the data is usually one the data does not have: books without a cost of
   goods give a gross margin of 100 percent every month, and every other check
   agrees. Such a number is not shown as an answer. A part that is 0 in some
   periods is ordinary. This check is listed only when it finds something.

### When the data cannot answer

The language model may say that the data lacks something the question needs, and
name one to four things it can show instead. The user sees the reason and picks
one, or writes something else. The choice is binding for the plan. This does not
count as one of the two questions the simple view may ask back, and it is asked
once: if the choice cannot be answered either, the reason is shown and the
wizard stops.

The fifth check leads to the same question without depending on the model. If
the model offers nothing, the ready questions are offered. The user can also
answer that zero is right, and then gets the number with a warning. What could
not be answered is written to `inbox/requests.jsonl` in the registry.

### What a failed check does

The second and third check are about the answer's first number, the one shown
large. A further number in the same table, such as the margin in percent beside
the gross profit, has a check of its own. It passes only when two things hold:
the metric's formula over the controls that agree gives the number in all, and
the shown rows give the same when they are recomputed from the rows behind them.
A ready question says how in `drill.also`, and names the parts in its controls
(`of: SUM(sales)`). A number that rounds may differ by half of its last decimal.
Without a control for every part it stays marked "not checked against the source".

If the first or second check fails, the build is undone and the user is told. A
plan the language model wrote gets one attempt at repair first. A control that
differs is shown on the answer with both numbers and the difference; a control
marked `strict`, or one that is more than a quarter off, undoes the build
instead. The user confirms the result before it
is saved.

Saying that a result is wrong keeps it until a new plan has been approved, and
the new build then replaces it. Cancelling removes it. Files another answer or
another model has come to use stay, and so does a file someone has edited.

### Numbers from two sources

A margin with revenue from the books and cost of goods from a webshop cannot be
recomputed from either of them alone. Its controls check one part each:

- **Each part against its own source.** The control names the part (`of:
  SUM(revenue)`) and is compared with that part, never with the finished
  ratio. A plan that compares an amount with a ratio is refused before it is
  built.
- **The parts give the number.** The controls' own values are put into the
  metric's formula, and the result must be the number shown.
- **Every source is checked.** The sources are read from the lineage of the
  columns in the formula. One without a control that agrees is named, and the
  check gets a warning.
- **The rows found each other.** The plan declares which columns the two sources
  are joined on, and the check counts: "1 040 of 1 055 orders found a customer
  in the books", with the amount on the rest. It is a warning when fewer than 98
  percent of the rows, or of the amount on them, found a partner, and a failure
  when none did. The count the other way is shown and not judged, because a
  customer without an order is no error. A join inside one source is not listed.
  The whole tables are counted, also when
  the answer uses only some of their rows.

havn cannot see whether two sources hold the same money, such as webshop orders
that are also invoiced. When a number combines amounts from two sources, the user
is asked before it is built, once per question. The question is triggered by the
plan's SQL, so it does not depend on the model thinking of it.

### Questions about a change

"Why did the margin fall in October?" is about one period and assumes a
direction. The answer then shows the number for October, not the newest one, and
says what happened: "The margin did not fall in October 2026. It rose from
79.61% in September 2026 to 84.54%." Below it stand the parts the number is made
of, with what each of them moved it.

The effects are worked out by moving one part at a time from the compared period
to the one asked about, in the order the plan lists them, and add up to the whole
change. When two parts changed together, the order decides how their joint effect
is shared. For a gross margin the discount and the cost of goods are measured
against sales before discount, so that selling more at the same prices moves
nothing. A check recomputes the number from the parts in both periods.

When the tables hold it, the answer also shows which product group, customer or
channel moved the number, and the sentence at the figure names the largest one:
"Power tools moved it the most, going from 30.96% to 3.40%. What moved it most
there: Discount." The groups' effects add up to the same change; six are listed
and the rest are one line. Such an answer covers what the table it is read from
covers. The order lines of a webshop are not every sale in the books, and the
page says so. All of it
is computed by the server, from the same query as the answer, and again after
every refresh. No row of an answer is sent to the model.

### What differs from the question

When the data cannot give what was asked, the plan says so in one or two
sentences ("The books have no cost of goods, so this is the operating margin").
They stand right under the number on the result, the saved answer and the first
page. What the answer takes for granted is listed on the same page.

What the user chose when asked is binding for the plan and for every later change
to it.

"Check again" on an answer runs the same checks on the tables as they are now.

## Meeting reports

A meeting report puts several answers together for one closed period, for
example when an accountant goes through the month with a client. Open
**Meeting reports** from the front page.

**Set it up.** Choose a month, a quarter, the year so far or last year. Only
periods that are over are offered, and the last closed month is chosen
already. Choose which answers to include and in what order. For the period,
each answer shows:

- the figure, computed again from the answer's own query. An average or a share
  is worked out over the whole period, not from other figures;
- the change from the period before and from the same period last year. A
  comparison the data does not reach back to is left out, and so is the
  percentage when the earlier figure is zero or negative;
- a chart of up to 24 months with the period in colour, and the five largest
  rows when the answer is split by something;
- how the figure was checked, or that it was not. The checks cover the whole
  answer and not only the period.

An answer without time in it, such as what is outstanding, is shown as it
stands, with the date the data was loaded. An answer whose table has one row
per quarter has no figure for a single month, and the report says so.

**Write on it.** There is a summary at the top and a comment for each answer.
Both are plain text and are saved as you type. No language model reads or
writes them.

**Prepare it.** A draft reads the figures again each time it is opened.
**Prepare** freezes the figures and the text. After that the report does not
change when data is refreshed. **Prepare again** opens it as a draft with
today's figures; readers and links keep the prepared one until the new one is
ready. Figures are read as the person who prepares the report. If a masking or
row policy limits that person, the report says that something may be missing.
A signed-in reader a policy limits does not see the sections it concerns in a
report someone else prepared, and cannot share that report.

**Share it.** A link opens the prepared report without a login, for 7, 30 or 90
days. It shows the frozen report and runs no query. Only a hash of the key is
stored, so copy the link when it is made. A link can be withdrawn at any time,
and the report lists every link with how many times it was opened.
`sharing.public_links: false` in `project.yml` turns these links off together
with public dashboards, and `sharing.max_public_link_days` caps how long they
last. Set `reports.base_url` when havn is behind another address than the one
you use yourself.

**Print or save as PDF** opens the browser's print dialog. The page is laid out
for A4, in light colours and without buttons. Chromium browsers add page
numbers. havn itself does not write the PDF.

**Have it made automatically.** Under a report, choose a day of the month and a
time. havn then loads the sources, builds the models and puts a draft for the
last closed period on the front page as "Ready for review". Nothing is
prepared or shared by itself. If the load fails, the draft still comes, and says that
new data was not loaded and which date its data has. This is a job in
`orchestration/` named `simple-report-...`, and it needs `havn serve
--schedule`. There is no e-mail.

Reports, comments and link hashes are in the warehouse (`_havn.meeting_reports`,
`_havn.meeting_report_links`, `_havn.meeting_schedules`), not in project files,
because they hold the company's figures. They are in `havn backup`.

## The language model

The ready questions need no language model. Neither does connecting the sample
sources, refreshing and checking an answer, or making a dashboard from a ready
set. A model is used for five things:

| Purpose | When | Model |
|---------|------|-------|
| `route_source` | The user types where the data is, instead of picking | router |
| `route_question` | The user types a question, instead of picking | router |
| `build_plan` | No ready question fits, or the user asked for a change | builder |
| `repair_plan` | A plan the model wrote failed a check | builder |
| `plan_dashboard` | The user describes the dashboard they want | router |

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
the ready questions, refreshes and existing answers carry on. `havn ask` and the
Ask page are not counted here; they have a limit of their own,
`ai.ask_monthly_token_cap` (see [Ask](ask.md)).

## What the language model sees

Whatever is listed here goes to the provider set under `ai:`. With a hosted
provider, it leaves the machine.

**Always sent:** the text the user typed, the names of sources, tables, columns,
models and metrics, and row counts. Column names are sent for hidden columns
too. A repair also sends the plan the model wrote and the names and outcomes of
the checks it failed, and for a failed link between two sources how many rows
matched. A described dashboard sends the titles and descriptions of the saved
answers and the ready questions, and no numbers.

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
