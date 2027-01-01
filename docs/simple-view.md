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
  default_view: simple      # simple | engineer: where "/" opens
  locale: en                # en | nb
```

```bash
havn serve --schedule
```

`--schedule` matters: without it, the refresh a user picks is saved as a job but
never runs on its own. Schedules follow the workspace's timezone.

| Key | Default | Meaning |
|-----|---------|---------|
| `simple_view.enabled` | `false` | Off: `/simple` says it is turned off, and its API answers 404 |
| `simple_view.default_view` | `engineer` | Where `/` goes. Somebody who goes to the simple view gets it from then on. The engineer view lasts as long as the tab, and the next visit opens what is set here |
| `simple_view.locale` | `en` | Language until somebody picks their own: `en` or `nb` |
| `simple_view.showcase` | `false` | On, for showing havn to others: the sample company and the sample webshop are not offered as sources, and a source read from a stand-in server (`HAVN_TRIPLETEX_URL`) is not marked "Test server" |

To try it without data of your own, pick the sample company as the source. It
is the books of an invented Norwegian trading company over the last 24 full
months: customers, invoices with the day they were paid, and a ledger with
purchases, payroll, VAT, running costs and the bank. Every voucher balances.
In the latest October the gross margin falls, and the reason is in the second
sample source, the company's webshop: its orders carry the same invoice numbers
as the books. The month the data ends can be fixed with
`HAVN_DEMO_END_MONTH=YYYY-MM`.

## Connect a source

The steps are the same for every source: choose it, log in where a login is
needed, choose the tables, load them, choose which columns the language model
may see.

**The tables.** Every table is listed with what it holds, and the number of rows
where the system gives it without counting. The suggested ones are ticked beforehand. A system with many tables has
them in groups, with a field to search in. A table that a ready question reads says which
questions go with it when it is unticked. The models that need a table that was
left out are not built, and the questions that need them are not offered.
"Koble til en datakilde" / "Connect a data source" is under "More in havn" on the
front page, and on the sources page. The sample company and webshop stand last once something is connected.
"Velg tabeller" / "Choose tables" on the sources page opens the same list later.
A table that is added has its columns asked about; those already decided are
not asked about again.

**The columns.** Every column of a chosen table is loaded unless you leave it out.
A column that is left out never reaches the warehouse. One the language model may
not see is loaded, and hidden from the model.

**A connection made another way.** A source that was connected with `havn connect` or in
the engineer view is on the sources page too, with "Velg tabeller" / "Choose tables". It keeps its login and
tables, and gets the names, checks and questions that go with the source. A script
somebody has changed by hand is left as it is.

**Nothing changes on the way.** Tables are loaded into a file of their own first,
in `.havn/wizard/staged/`. A load that fails, or a step that is left, leaves the
project as it was. When something fails while the tables are put in place, the
project is put back.

| Source | In the form |
|--------|-------------|
| Sample company, sample webshop | Nothing |
| Tripletex | API token |
| Spreadsheet | A file |
| Google Sheets | Link to a sheet shared with everyone who has the link |
| Shopify, HubSpot, Stripe | The key each of them gives you |
| PostgreSQL, MySQL, Amazon Redshift | Address, database, user name and password |
| Snowflake, BigQuery, Databricks | As above; needs that vendor's Python package on the server |
| Files in Amazon S3 | Address and access key |
| Web address | An address that answers with JSON or CSV, and a key if it needs one |

The front of the list has the most common ones, and "Noe annet" / "Something
else" has the rest. Typing the name of a system finds it without a language
model.

**Web address** is for a system that is not in the list and has an API. The
address gives one table. havn works out where in the answer the rows are and how
to get the next page, and the load stops with an error when it cannot follow
the pages. For a system havn does not know, the last step offers this and the
upload of a file.

Webhooks and Google Cloud Storage are set up in the engineer view.

### When a source does not load

The front page and the sources page say why, in plain words and without
anything the system answered that could hold a key. The rows from the last load
stay. "Hent nå" / "Load now" tries again and builds what reads the source.
"Endre innloggingen" / "Change the login" opens the form with everything but the
secrets filled in, and the old login is in use until the new one has loaded.

## Connect Tripletex

Pick Tripletex as the source. The form shows how to create an API token in
Tripletex and asks for it, and for the first date to load. havn suggests
customers, outgoing invoices, the chart of accounts and the ledger postings, and
offers every other list Tripletex has for the company: orders, suppliers, projects, hours,
payroll, travel expenses, stock, VAT returns and more. Lists with dates are loaded from the first date
until today. A list from a module the company does not have is skipped, and the load says which.

After the first load, havn fetches the last three months again each time, and
older months with an unpaid invoice. Everything is fetched once a week. To
change that, give `load()` in `ingest/connector_tripletex.py`
`recent_months` or `everything_every_days`.

Each load ends with a comparison: what every account changed by in every month is held
against the trial balance ("saldobalanse"), which Tripletex adds up itself. A month that
differs is fetched again, so a correction far back is in place after the same load. A new
text on an old voucher changes no amount and can take up to a week.

If a difference is left, some postings did not arrive. The front page and the sources page
name the source, "Se forskjellene" / "See the differences" lists the accounts and months with both amounts,
an answer made of the ledger gets a note among its checks, and "Needs attention" in the
engineer view has it as an error. The usual reason is that the user behind the token cannot
see some vouchers. A user who may not see the trial balance can still load; the sources page
then says that nothing was compared. How Tripletex counts the closing of a year in its trial balance has not been
seen against a real company.

A script made by an older havn has its own copy of the connector's code. It works
as before, fetches everything each time and gets no corrections from havn. Data >
Data sources in the engineer view points it out, and "Regenerate" makes a new one.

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
developer pages. It has loaded an invented company in Tripletex's test environment,
and has not yet been run against a real company, neither with the company's own token
nor with an accounting office's.

### Postings that look odd

With the ledger and the chart of accounts comes a model, `gold.odd_postings`. It
is built after every load and has one row for each thing worth a look:

| `kind` | What it means |
|---|---|
| `same_bill` | Two bills from a supplier with the same number, give or take letters, something added or two digits that changed places, or with the same amount where a number is lacking. Also the same text and amount |
| `same_voucher` | Two vouchers in a month with the same amounts on the same accounts |
| `invoiced_twice` | Two invoices to a customer for the same amount within 60 days, where both have not been paid |
| `cost_twice` | The same cost within 30 days from a bill, or an expense claim, and straight from the bank |
| `paid_too_much` | More has been paid on a bill than it was for |
| `paid_otherwise` | A bill paid once, with less than it was for, and the rest left for 60 days |
| `customer_credit` | A customer has paid more than the invoices, and still has it to their credit |
| `wrong_customer` | A payment that is exactly what another customer owes, and nothing this one was invoiced |
| `payment_as_sale` | Money into the bank posted straight to sales, with no invoice in between. Not where sales usually come in that way, as in a shop |
| `unusual_vat` | Another VAT code than the supplier or the customer otherwise has, or more VAT deducted than on everything else on the account |
| `unusual_account` | The only bill from a supplier that is not on their usual account |
| `unusual_bill` | A bill far outside what the supplier's bills vary between, or another amount once where it is always the same |
| `unusual_date` | A voucher dated more than 150 days before all those entered around it |
| `asset_or_cost` | 30,000 or more on an account for small equipment, or less than that on one for assets |
| `left_standing` | Money set aside for a cost, or paid ahead, that nobody has touched for 120 days |
| `cost_missing` | A month without a cost that was there in all but one of the months before, and is much the same each time. Not when the same month was empty the year before |
| `bill_missing` | The same for one supplier, on an account where others bill as well |
| `not_invoiced` | A customer invoiced every month for half a year and not this month, but again the next |
| `far_above_normal` | A month where a cost account is far above the highest of the twelve months before |

When there are any, the front page says how many, and so does Home in the engineer
view under "Needs attention". Both open the list, where
[each row is judged](#going-through-rows). They never stop a build. The limits are at the top of
`transform/gold/odd_postings.sql`. A file you have changed is not replaced when the connection is changed.
No language model is used to find them.

The list does not find everything, and much of what is on it turns out to be right. It compares numbers,
dates, accounts and VAT codes, and does not understand what a text says: a private purchase, somebody else's
bill or a credit note booked as a bill is only found when its amount or account stands out too.
The newest month is not judged for what is missing until something is posted in the next. Tax and what is done with the
result (accounts from 8200) are not judged by month.

A bill that was entered twice and then reversed is not listed. A voucher counts as a reversal when it
has the opposite amounts on the same accounts, so a credit note for the whole bill does too. havn finds
this from the amounts: it does not read which voucher Tripletex says was reversed.

Rows about the same thing are one case, with one answer: the same bill three times, a cost that is missing one
month and high the next, a month that is high because of one bill, or payments of one kind booked
as sales. A case says how much money may be wrong. That is the most it can be, not what is known to be.

A project that has the model from before gets this one when the connection is changed, as long as nobody has
edited the file.

A project that had Tripletex before 0.9.1 gets the model the next time the
connection is changed on the sources page. In a model from 0.9.1, change
`@assert row_count = 0` to `@assert judged(flag_id, amount)` to judge its rows.

### Going through rows

A model can list rows for somebody to look at. The page "To go through" shows
those nobody has judged yet, the newest first. For each one:

- "It is fine" asks why. The row does not come back unless the amount changes, and
  then the page says what it was judged on and what was said.
- "Needs fixing" can have a note. The row moves to "To be fixed". When it is put right in the books it goes from
  there with the next load, and stands under "Judged" as put right. "Load now and check" does it at once. If it is
  still there a week later, it waits for somebody again. If the amount has changed, it does so straight away.
- "Say it of every row like it" covers those that are there and those that come
  later. Choose what they have to be alike in, such as the account and the month of
  the year. The page says how many of the waiting rows that is.

Claude can look into them first: press "Have Claude look into" the rows, or tick that
it does so after every scheduled load. It says which rows look fine and what explains
them, and what to check in the others. The front page then counts only those that need
somebody. Claude can be wrong, so a row waits until a person has judged it. "Accept all"
takes those that look fine, with what was written as the reason.

A voucher number opens the whole voucher.

Tick several rows to say the same of all of them. Under "Judged" is who said what,
when and why, and "Open again" takes it back. Judging takes the permission to write;
others see the list. Any model can have such a list:
[Rows people go through](quality.md#rows-people-go-through) shows how.

### A company in Tripletex's test environment

Whoever has a test account signs in with two tokens and no API key. Press "Jeg har en
testkonto" / "I have a test account" under the key, and paste the consumer token and the
employee token. havn then reads from `api-test.tripletex.tech`. The same button takes you
back to the API key.

### Demonstrate without an account

Whoever runs havn can set `HAVN_TRIPLETEX_URL` in the environment of
`havn serve` to the address of a server that stands in for Tripletex, for
example `http://tripletex-mock:8080/v2`. Every request then goes there, token
included, from the wizard and from every later load. Only a source connected with a test
account goes to Tripletex's own test environment. Plain http is accepted for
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
  decimals becomes `DECIMAL`. A column with nothing but percentages is in percent:
  25 % becomes 25, and the name of the column says percent.
- Organisation numbers, phone numbers, bank accounts, order numbers and anything
  with leading zeros stay text. So do whole numbers in a column that is called
  "Project", "Department" or another word for one thing.
- `31.12.2026` and the other usual ways to write a date become `DATE`, or
  `TIMESTAMP` when there is a time of day.
- `7:30` in a column of hours is 7.5, and `1/7-26` is a date. The step says in how
  many ways a column was written, and lists the cells it could not read.
- A last row is left out when one of its cells is just "Sum", "Total" or "Totalt",
  and so are title lines. The step says how many.
- Names and birth numbers are covered until you press "Vis" / "Show". A column of
  birth numbers is left out unless you choose "Tekst" / "Text" for it.

A workbook with several sheets lists them, and the ones to load are ticked.
Sheets with the same headers, or nearly the same, can become one table, with the name of the sheet in
a column of its own; otherwise each sheet is a table. The first rows of every
table are shown before it is loaded, one after the other, or all are loaded
after the first. Sheets without rows are named and left out.

A project can have many spreadsheets. Each has the name the user gives it, a
table `landing.sheet_<name>`, a view `bronze.sheet_<name>` and its own ingest
script. With several sheets, each table has the name of its sheet at the end. Column names are made safe for SQL (`Beløp eks. mva` is
`belop_eks_mva`), and the original header is kept as the column's description.

Somebody who may not run Python can upload a file all the same. havn writes the script
that loads it, and it does nothing but read that file. Databases and other systems
are connected by an administrator.

Several files can be chosen at once. Each becomes a spreadsheet of its own, named after its file.

"Last opp ny fil" / "Upload a new file" on the sources page replaces the rows of
one spreadsheet and builds what reads it again. Columns are matched by header,
so they may move. A file that lacks a column something is built on is refused.

"Se hva som kom inn" / "See what came in" on the sources page shows, for each
table, the rows, the first and last date, and for a ledger the vouchers, debit
and credit.

The files are kept in `.havn/wizard/files/` in the project, under names the
server makes. When a column holds customer names or organisation numbers and
accounts are connected, the last step says how many of them the accounts know.
That is counted on the server and not told to the language model.

`.xlsx` files are read with Python's standard library, so formulas are read as
the values Excel last saved. A merged cell with a text or a date counts for every
row it covers, as Excel shows it, and the preview says how many rows that is. A
merged cell with a number stays on its first row, since it would be added up once
for each.

## One connection per source

Apart from spreadsheets and web addresses, which can be as many as you like,
each source loads into its own fixed tables, so a project has one connection to
it. Connecting the same source again replaces the connection: the next load
brings in the new account's data, and the answers already saved are then about
that data. The form says so first. The old login stays in use until the new one
has loaded. A connection made in the engineer view is
left alone, and has to be changed there.

Different sources live side by side, each with its own job. Two of the same
kind, such as two accounting systems, do not: both would fill the same shared
tables. They take each other's place instead.

### From the sample company to your own books

Picking Tripletex while the sample company is connected, or logging in to
another company, keeps the saved answers. havn loads the new books beside the
old ones, builds the models on them and runs every answer with its checks. A step then
lists the answers that will be calculated again, those with a check that does
not agree, and those the new data cannot give. Nothing has changed until
"Bytt" / "Switch" is pressed. Then the old tables go and everything built on them
is built again, so no figure mixes the two. If that fails, the old books are put
back.

An answer over two sources is in both their jobs, and each of those jobs loads
both sources before it builds the answer.

## The ready questions

| Question | Needs |
|----------|-------|
| Income statement, with the year before | ledger |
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
an invoice was paid, and the product groups are read from the sample webshop
only. Data from the other sources is asked about in your own words.

A ready question whose metric or model name is taken by something of yours gets
another name and works as before. If its own calculation cannot be used in your
project, the language model writes one for the same question.

Overdue days are counted to the latest invoice date in the data, not to today,
so the number and the control it is compared with stay the same between two
loads.

"Bank balance per month" says in a sentence how long the money lasts at the pace of the last six months, or that the
balance is higher than it was six months ago. It leads to [the cash flow](#cash-flow-for-the-coming-weeks), which also
counts unpaid invoices and bills. Where some of the balance is tax withheld from wages (account 1950), it says how much.

In any answer over time, a second number that is missing in many of the months is not drawn. A line under the chart says
so, and the number is in the table.

### The income statement

"Income statement" adds up the general ledger line by line, with the same days a year earlier beside
it, and subtotals such as gross profit and operating result. A file in Excel has the subtotals as formulas.
Accounts are put on a line by the first four digits of their number, by the Norwegian standard chart of
accounts. The allocation of the result for the year (8800 to 8999) is left out.

An account that is in use and fits no line, such as one in the 9000s, is asked about before any total is
shown. More than eight of them are asked about by the hundred. When a new one comes into use later, it stands
on a line called "Not placed", which is part of the total, so the result still agrees with the ledger. The page
then has a link to place it. The choices are kept in `transform/silver/result_lines.sql`, which an engineer can
edit: where two ranges hold an account, the narrowest counts.

## Disconnect a source

"Koble fra" / "Disconnect", under "Mer" / "More" at the source, removes what connecting the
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
decided on. A column that appears in a source later shows up there too. A view
or model is only listed as undecided when havn cannot tell what a column of it
is made of; otherwise it follows the columns it reads.

## What the company has calculated already

Silver and gold models can be asked about too, also when nothing is connected
here. The language model gets their columns and descriptions, and the metrics in
`metrics/` with their formulas. It gets example values only from columns someone
has chosen to show. It is told to build on them where they fit, so
that "active customer" means the same in a new answer as it does elsewhere. A
new answer reads an existing model but never changes it. It gets a metric of its
own, with the same formula when it asks for the same number.

When a number is built, havn looks for a silver or gold table that holds it
already: the same rows, and the same or nearly the same values, whatever the
columns are called. If there is one you are asked "Shall the answer be read from
there?" With yes, the new model is only a view of the table that is there. With no,
the answer keeps a table of its own. havn asks once per question, and does not
ask about ready questions.

## The pages

The front page asks "What do you want to know?" first. A typed question starts
at once, and up to four ready questions that have no saved answer yet stand
under the field. A text that asks for a dashboard goes on to the page that makes
one, without being typed again. Below is what you have put on your front page, and
nothing else: a dashboard, and answers with their figure, a small chart and the
caveat. Everything that is saved is under "Answers" and "Dashboards" at the top.
Under the dashboard one line says that
the figures are checked and when the oldest was updated; a figure that is not
checked, or that failed a check, says so itself. On a phone the period is one
choice beside the dashboard's name. Everything else is in two closed lines at the
bottom: "What you have asked before", and "More in havn" with how many sources
there are and when the oldest was loaded, what can be made, reports, exports and
settings. A source that did not load, or that is a test server, is named on the
page itself. Before there is an answer or a dashboard, the links are open.

An answer shows its figure, one or two sentences, the caveat if there is one,
and the chart. One line then says what the checks were made against and how many
agree. A check that failed or was not done is listed above that line, open. The
passed checks, the table, and how the number is calculated (steps, assumptions,
tables read) open on request. Under the table, "Download as Excel" saves a
workbook with numbers as numbers and dates as dates, a sum under what can be added
up, and above it the title, the figure, the caveat and what it was checked against.
"As CSV" gives the plain file, with semicolons and decimal commas in Norwegian and
commas and points in English. Neither has a column you may not see. The rows behind
a number can be saved in the same way. A table with groups, such as costs per
account, can be shown with a sum for each group. A number in
the table opens the rows behind it, and the browser's Back closes them again. A number
that is not made of rows, such as the length of a city's name, opens how it was
worked out and no rows. Under it, or under the rows, stands the line of SQL it comes
from, such as `LENGTH(city)`. The
rows have the customer and the text of the voucher when the accounts have them, and
for unpaid invoices how much is 1 to 30, 31 to 60, 61 to 90 and over 90 days late.

A voucher number or an invoice number among the rows opens the whole voucher, with every
posting on it. From Tripletex it has a link that opens the voucher there, with the reader's own login, so
Tripletex decides who may see the document. Tripletex does not document that address, and the link has not been
tried against a real company. Books from a test server have no link. "How it was calculated" under
the rows has the steps, when the data was loaded, whether it agrees with the trial balance and the way from the source.
"Print" takes all of it, with up to 1000 rows. A figure on a saved answer has an address of its own.
Whoever opens it sees what their own access allows.

Some questions are best answered in words: the five most important things to
know, why a number moved, whether one shop sells more than another. The answer
is then sentences, each with the numbers it was written from under "Show the
numbers", and "Make a chart of this". A sentence that does not agree with its
rows is left out. This needs a language model that may see results. Under the
answer you can ask a follow-up, such as "why is that?" or "show the first one as
a chart". It is answered with what you asked and were told before it in mind, and
stands under that. "Save the answer" keeps the page among your answers, where
only you see it. A chart can be asked on in the same way: what the chart itself
cannot answer is looked for in the data, on a page of its own.

The chart shows what was asked:

- several numbers, such as income and costs per month, stand beside each other.
  A percentage or a count of something else gets a chart of its own under the
  first. Ask for "the same chart" and it becomes a line in the first one, with
  an axis of its own on the right in the line's colour;
- a table when you ask for one. It stands where the chart would;
- a number split over time, such as revenue per product group per month, is
  stacked, or side by side or one line per name if you ask for that. "Share of"
  gives a pie, or shares over time. With more than seven names the largest are
  shown and the rest are added together as "Other", which the page says. What
  cannot be added up, such as a percentage, gets no "Other";
- lowest or worst first stays that way, and the sentence says "lowest";
- a number of rows in the question ("the 20 largest customers") is the number
  of rows shown, also on a tile and in a meeting report. "The three largest and
  the three smallest" shows both ends. Otherwise ten are shown, and the line
  under them says how many there are, and a tile shows eight. A list is cut
  only when that leaves out at least half as many names as it shows: eleven
  cities on a tile are all shown, and so are fifteen in an answer. A list with
  an order of its own, such as weekdays, months or age bands, is shown whole;
- "sorted by city" stands in that order, with the city written after the name;
- a number that is only there for the sorting, as in "1 Monday", is not shown.

The large figure above a list says what it is of: all of the names together, or
the ones you asked for, with all of them in the line below. When the names have
no number together, such as the highest price of each, there is no figure. A
share of 0 or 100 % is also said in words.

Every period the answer holds is in the chart. havn reads from the dates in the
source which days the data covers. When it covers only part of a period shown, the
answer page and every tile say so ("The first numbers are from 1 December 2024. So
only part of Q4 2024 is included."), and no number is compared with
such a period: a column with the year before is left empty there. When a question names a period
without numbers, the answer says so and which periods there are. A quarter or a
year that is still running is in the chart, and a line says how far it has come.

Before a new answer is calculated, a page says what it will contain. How it is
calculated is folded for a ready question and open when a language model wrote
it.

Before there is an answer, the front page shows one number that needs no
question: sales on the last day in the web shop, or in the last whole month of
the books. "Follow this number" asks a question that keeps it, and "Take away"
removes it for everybody. It is worked out while the page is read, with no
language model, and nothing is saved.

## Change an answer

A question goes straight to its number. How it was calculated, what you answered
along the way and which tables it reads are folded under it. The plan comes
first only when the question uses columns that are hidden from people, or when an
administrator has chosen "Before it is calculated" under "Our rules". Then nothing
is calculated until you say so.

The number stands beside "Change something". Say it in your own words:
"per year instead", "without credit notes", "as a table". The language model
gets the plan it is to change and is told to change only that, so what nobody
asked about stays as it was. This goes for ready questions too. A change takes a
minute or two; one that is only about words, the chart or the order needs no new
calculation and shows at once when the model has answered. There is no limit to
the number of changes other than `monthly_token_cap`.

A saved answer has a field of its own at the bottom of its page, "Ask more or
change it". At the end you choose between replacing the answer, which
dashboards and reports then follow, and keeping both. The name can be changed on
the page itself, without a language model. So can the chart: "Show as" above it
offers every form the numbers can take, such as bars, a donut, a treemap, a
waterfall, areas, a map or a table. A tile
that shows the answer in a form of its own keeps that form.

### Numbers on a map

A number per town, municipality, county, country or continent can be shown on a map. Choose
"Map" under "Show as", or ask for it: "Revenue per city on a map". Towns are
circles, where a larger circle is a larger number. Municipalities, counties,
countries and continents are areas, where a darker colour is a larger number. Names that are not
found on the map are listed under it with their numbers.

"Customize" on a tile has the rest. "The map shows" is the piece of the world:
the places in the answer, the Nordics, a continent or the whole world. "Drawn as" can
add the places together to their municipality, county, country or continent. [Charts on a
map](dashboards-sharing.md#charts-on-a-map) says which names havn knows.

### Put a number together yourself

"Put a number together yourself" under "More in havn" on the front page, and in the
list of answers to add on a dashboard, makes an answer without a language model.
Choose a number the project already calculates, what to split it by, and whether
it is per month, quarter or year. Tick the names to keep if only some of them
are wanted. The page shows the figure, the chart and the table as you choose,
and saves it under the name you give it. Started from a dashboard, it is put on
that dashboard.

What is saved is an ordinary answer on a metric of the project: it can be
changed in words afterwards, put in a meeting report, and opened in the engineer
view like any other. A number nobody has asked about yet is made by asking.

The answer you have stays as it is until the new one has passed its checks and
you have confirmed it. If the change does not work out, nothing has happened to
it. A replaced answer's models stay in the project, as a deleted one's do.

When the source has no schedule, its numbers are updated every morning at 06:00,
or only when somebody asks if they come from an uploaded file. When it has one, a
new answer follows it. The last page says how often that is and lets you change
it. A schedule concerns every number from the source.

## Appearance

The simple view is light or dark as the device is. "Dark" and "Light" in the menu
under your name change that for this browser, and do not touch the theme of the
engineer view. The link to the engineer view is in the same menu, and under "More
in havn" on the front page. A report is always light.

### The company's colours and font

"Colours and font" in the settings, beside the logo, holds the looks of the company:
up to eight colours, a background, a colour for the text and one for lines and links, a
font by its name with one that takes its place, and how amounts are written on
dashboards: whole kroner, with øre, in thousands or in millions. One of them is the look everything uses. The same
is in the engineer view under Settings, "Colors and fonts".

- Dashboards, answers and meeting reports use the company's
  look. Under "Look" on a dashboard, or in its settings in the engineer view, another
  saved look, a theme, colours of its own or none can be chosen.
- With fewer than eight colours, lighter and darker ones of them are made for a chart
  that needs more. A colour that would hardly be seen on a dark page gets a lighter one
  there. A text colour that cannot be read on the background is not used.
- A card whose numbers are all amounts is written the way of the look. A count or a
  percentage never is, and a format somebody has chosen for the card stays.
- The font is not sent to the reader: it is shown on machines that have it, and the
  other one on the rest.
- "Read a Power BI theme file" takes `dataColors`, `background`, `foreground`,
  `tableAccent` and the font in `textClasses`, and names what it left out.

The looks are kept in `simple/looks.yml`, which can be edited by hand.

## Dashboards

A dashboard puts saved answers on one page. "Add to dashboard" on an answer
puts it on the one there is, or asks which when there are several. The rest is
done on the dashboard itself, after "Change": show a tile as a figure, a line,
columns, bars, a pie or a table, or split by name over time, among the forms its
answer can be drawn in. Choose whether it is per day, week, month, quarter or
year and how many rows a table shows, give it another name, remove it, and move it
by dragging, with the arrow buttons or with "First". Bars, a pie and a
table can be put in order: largest first, smallest first or by name.
Press a mark in a chart to keep its label on the page: the name, the number in
full and its share of the total. Press "Other" to see what is in it.
Choose how many names a chart shows: as many as fit, any number, or all.
"Customize" opens the rest: how wide the tile is (narrow, wide or the full page), how
high its chart is, whether the names not shown are added together as
"Other" or left out, the order, a colour for each name and for "Other", a box
for writing the numbers in the chart, smaller or larger text, and whether amounts
are in whole kroner, with øre or in 1000 kroner. "A colour of
your own" stands last in the list of colours, and those you have mixed can be
chosen again for every chart on the dashboard. Every change
is saved as it is made, and can be taken back: "Undo" at the bottom of the page,
or Ctrl+Z, goes back through the last hundred things that were done, and "Redo" or
Ctrl+Shift+Z forward again. The steps are the same in the engineer view. One that
somebody else took is named first, and taken back at the next press. A form the numbers cannot take is drawn as the nearest one, and the
tile says why: a pie of numbers below zero stands as bars. A dashboard that
starts empty stays open for the next answer until "Done".

"Write a text" and "Add a picture" put a tile of your own among the answers. A
picture is a PNG or a JPEG of at most 1 MB. The server keeps only what is drawn:
where and when a photo was taken is removed.

In a table with a number from an answer, press the number to see the rows it is made of.

"Look" gives the whole dashboard one of six themes, a background colour and one of
five fonts. The colour of the text is worked out from the background, so that it can
always be read. Paper gets the same background, and is light when none was chosen.

"More" has what is done with the dashboard as a whole: print it or save it as a PDF,
add it to your front page, copy it, or delete it. A deleted dashboard lies in the bin
under the list of dashboards for 30 days, and comes back with its tiles, places and
look. Links to it and reports made from it by themselves stay off. Before a dashboard is
deleted you are asked whether the answers that are nowhere else shall go too; they lie
in the bin with it. Before an answer is deleted the page says which dashboards and draft
reports it is on, and offers to take the calculation, the tables and the scheduled update
when nothing else in the project names them. Files you have edited are never taken.

- **One period for the whole page**: the last 12 months, this year, last year,
  all, any year, quarter or month there is data for, or two dates of your own.
  The last 12 months are whole ones. A line under the period says when the running
  month is left out, and one press adds it. It is then said to be unfinished.
  An answer per month takes whole months, and the tile says which. Per quarter,
  the last 12 months are four quarters with the running one as the last. When
  that leaves out the first months of the period, the tile names them. A
  split with no step of time in it, such as revenue per city, is added up over
  the period too, as long as its number has dates. What stands at the end of a
  month, such as what customers owe, and a number without dates are shown as
  they stand now, and the tile says so. A tile counted per year says above its
  figure what it shows instead. A dashboard you have
  described opens with the period you wrote, or with this year when its numbers
  are about this year. A period chosen after "Change" is the dashboard's own and is
  what everybody meets. One chosen while reading is the reader's own and changes
  nothing for others: the page says "Your choice" and takes them back with one press.
- **A name with a time in it decides.** A card called "Result October 2026", also
  when you gave it that name, stays in October and says that it does not follow
  the period. A period that is not over says until which day it is counted.
- **The figure is what was asked for.** A question about which one, such as the
  best seller, has the name largest and its number beside it. With several
  numbers, the largest one says which it is. A highest, lowest or average says so.
- **What a number leaves out** stands in full on its tile.
- **The currency** stands once, after the large figure, when the number is an amount
  of money and the project or its accounts say which currency it is in. When nothing
  says it, the answer asks once, and **Our rules** has the choice. A count has the word for
  what is counted after it: "27 stops". So have the label of a bar you press and
  the rows behind a number.
- **The others.** Under a chart that shows the largest only, a line says how many
  there are in all and what the others come to together. "Show all" on the page of
  an answer lists every name, up to 1000 of them, and what else is known of each,
  such as an address, stands under it.
- **Losses are red** where the number is a result, a margin or sales against a
  budget. A colour you have chosen for the chart stays.
- **A missing budget is not 0.** It is empty in the chart, and the second number
  on a tile covers the same months as the first. Where it cannot, the tile says
  which months each is for.
- **The numbers are the answers' own.** A tile reads the answer's table with the
  answer's metric, narrowed to the period, as the signed-in user. A total over
  several months is worked out from the rows, never by adding up the months, so
  a margin over a year is the year's margin.
- **The change under a figure** compares whole months: a running month is left
  out on both sides, and the tile says so. A percentage changes by percentage
  points.
- **Checks and age** stand once under the dashboard. A tile says it itself when a
  check failed or the last refresh failed.
- **Figures havn cannot check**, such as a chart with SQL of its own, are named once
  under the page too. Whoever may change the dashboard can say "I have checked them",
  and the page then has their name and the date. It goes back by itself when a query,
  an answer, a metric or a model behind the figures is changed. New rows do not
  change it.
- **Numbers for fewer months than the page** say which months they are for.

### On paper

"Print or save as PDF" under "More", or Ctrl+P, shows the sheets before they are
printed: the dashboard as it looks, on its side, with the name, the period and the
filters on top. Choose between the whole page on one sheet and a readable size over
several, where no card is split and none stands alone. A table that has more rows
than its card has room for says so, and follows in full after the page with its
total last. Dashboards with tabs get a sheet for each, or one for the open tab. The
paper is A4, A3 or Letter, either way up, and havn remembers it in the browser.
Links to a dashboard and published dashboards print the same way.

### Make one for me

"Make a dashboard for me" makes one at once: of the answers you have, up to six, and
of the first ready set while they are fewer than three. It is changed as any other.

"Si hva det skal vise" / "Say what it is to show" on the page of the dashboards offers
the ready sets: profitability, money in and out, webshop and books, sales and
customers. The sets the connected sources cover are shown. The answers a set is missing are built one after the other, each with its
own checks, and refreshed every morning unless the source already has a
schedule. An answer that fails is left out and named, and the rest are kept. "Try to
make them again" on the last step has the language model plan the ones that failed,
and adds them where they were to stand. A ready set does not call a language model
otherwise.

You can also describe what you want to follow, such as "profitability per year".
What you wrote decides what is on the dashboard. The language model names the
numbers it takes. A saved answer or a ready question is used when it is exactly
one of them, shown per the length of time you asked for: in the unit you asked
for, with the period you asked for in it, and with words in your language unless
you name it by its title. When a number cannot be
drawn the way you asked, such as a margin as a pie, the proposal says why and
what it is shown as. Every other number, five
at most, is planned as a question of its own: the model writes the
calculation, and havn checks it the way it checks any new question.

Before anything is built you see each number, how it is shown and how the new
ones are calculated. When something in your description can be read in two ways,
you are asked first. A number the data cannot give is named with the reason.
Planning takes about a minute.

The new dashboard opens when it is ready. It is on your front page when you put it there.

### Change it in your own words

"What do you want to change or add?" on a dashboard takes a sentence, such as
"remove revenue, add wages per quarter and show the profit as a line". It can
change how a tile is shown, its length of time, width, name and place, how its
number is worked out, remove tiles, add new numbers, put a line of text on the page
(such as "write over the margin that freight went up in October"), and change the name of the dashboard and the period it
opens with. The field is there for those who may both change and build.

You see each change before it is made, and how new numbers are calculated. A
tile you did not mention stays as it is. What cannot be done is said. When a new number cannot be made, the dashboard is left as it was and
you choose whether to make the other changes without it.

A tile made in the engineer view can be moved, renamed, resized or removed, but
not calculated another way. If someone else changes the dashboard while you are
at it, both changes are kept, and you are told when a tile you wanted to change
has been removed.

A question the dashboard suggests goes the same way, and ends up on that
dashboard. It stays among the suggestions until it has its tile.

### Colours, numbers in the chart and goal lines

Say how a chart is to look, in a question, in the description of a dashboard or
in a change to one: "make the costs red", "write the numbers on the bars",
"remove the grid lines", "draw a line at 500 000 named Goal". What can be set:

- [colours that follow the number](dashboards-sharing.md#colours-that-follow-the-number), such as green for low and red for high, with limits of your own if you want them
- how transparent the circles on a map are
- the colour of one number, one name or the whole chart. One colour for a chart
  with several names gives each a shade of it, and no two series get the same
- whether numbers that count different things share one chart
- the numbers written in the chart, the grid lines and the key to the colours
- lines across the chart, each with a text and a colour
- a text for each axis, and where the axis of the numbers begins and ends
- how many rows a tile with names shows
- smaller or larger text in the chart
- "the usual colours again", and the same for each of the others

A colour named in plain words is one of havn's own, which can be seen on light
and dark pages. A code such as `#1f77b4` is used as it is. If it cannot be seen
on one of the two, a nearby colour is used there, and you are told which. You
are also told when a name was not found in the data, and when a kind of chart
has no place for what you asked, such as a line across a pie.

The look is kept with the tile or the answer. The simple view, the engineer view
and meeting reports draw it the same way. A colour given to a name from the data, such as
a customer, is not sent to the language model later, and is left out when a
question is suggested for other workspaces.

### Update the numbers

When an answer has other numbers than the last time you looked, a line above it
says how much and from when, and "See what" opens the lines that moved. It holds
whatever changed them, and the line stays for a day.

When newer data has been loaded than a number is made of, the answer, the tile and the
report say so. An answer has "Update the numbers" beside it.

"Update the numbers" loads the sources behind the tiles and builds what is made
from them, each job once. The page shows how many are done. A source that fails
is named, and the others are loaded all the same.

### How fast the numbers come

The server keeps a page it has built: the front page, an answer, and a
dashboard for each period. It is used again for as long as the rows in the
warehouse, the rules for who sees what, the project's definitions and the
reader are the same. The rules are read on every request and are never taken
from what is kept, so a mask or a row policy applies on the next reading. Two
people never share a page. A kept page is at most ten minutes old, which is
the longest a number read from a file outside the warehouse can lag.

When the warehouse file has changed, the tables are read through once to see
whether any row has. Above five million rows that is skipped, and the pages
are built again after every write to the warehouse.

The browser shows a page it has read before at once and asks for it again
behind it. On a dashboard it reads the other usual periods ahead, so that
"This year", "Last year" and "All" are there when they are chosen. A month
chosen under "Another period" is asked for when it is chosen.

`HAVN_PAGE_CACHE=0` in the server's environment turns the kept pages off.

### On a big screen

"Show on a big screen" fills the screen with the tiles and nothing else, laid out as on the page, two rows at
a time at most and a row alone when it needs the height. Arrow keys, space or a tap go to the next ones, `D` switches
between light and dark, and Escape ends it. "Turn pages automatically" goes to
the next tiles every 20 seconds, for a screen on a wall, and is remembered in
that browser. The numbers are read again every five minutes.

### On the front page

Everybody has a front page of their own. "Add to front page", under "More", puts a dashboard or an answer
on yours, and "Remove from front page" takes it off. It needs no more than `read`, and changes nobody
else's. Nothing gets there by itself. There is room for one dashboard, the last one chosen, and for any number
of answers under it, in the order they were put there. An answer that is a tile on that
dashboard is not shown twice. The dashboard has the same period control and the same widths
as on its own page. The choices are kept in `.havn/wizard/fronts.json`.

"Edit front page" gives every answer and graph a grip to drag it by and a cross that takes it off. Without it, hold one for
a moment and either drag it or choose from the menu that comes up. The others make room while it is moved, Escape puts it
back, and "Undo" stands in the bar afterwards. A dashboard's own page works the same way for those who may change it. The
order of the answers is each person's own. A graph moved on a dashboard is moved for everybody who opens it.

Before 0.8.12 there was one front page for the whole workspace. What was on it is what everybody
starts with, until they change their own.

### In the engineer view

It is the same dashboard as in the engineer view, and opens in both. A widget
with SQL of its own has its SQL changed in the engineer view, and its colours, its
numbers at the marks, its key, its text size and its place in either. Deleting an answer leaves a tile that says so.

A chart built in the widget editor follows the period chosen here when it has a
period column, which the editor sets by itself for a table with one date in it,
counting a date and its month as one
(see [Dashboards](dashboards-sharing.md#the-period-of-a-dashboard)). Its columns
are shown with the names typed in the editor. Without a typed name, a column
such as `amount_ex_vat_sum` reads "Amount ex vat", and a count reads "Number
of".

Someone who may open the engineer view and may change the dashboard has "Edit in
the engineer view" at the bottom of the page, and under "More in havn" on the
front page. It opens the same dashboard in the editor, ready to be
changed. Under "Change", every tile has the same link, which
opens the editor on that chart. In the engineer view, "Show in simple view" on
the dashboard and in the menu of its card in the list leads back here.

What is changed there shows here the next time the page is loaded:

- The title of a chart, its SQL, and the settings of the chart: colours, numbers
  at the marks, grid, legend, lines at a value, the titles and ends of the axes.
- The chart type. A donut there is a donut here, and so for every type the editor
  has: both views draw with the same components and the same numbers. A type the
  numbers do not fit, such as a pie where some are below zero, is shown as
  something they do fit, the same in both views, and the engineer view says so
  under the title.
- Places and sizes, tabs, filters, saved views and the look of the page. What is moved
  or resized in one view stands there in the other. On a phone the cards come one
  under the other, in reading order.

A dashboard nobody has arranged flows with the width of the window. The first card
somebody moves or resizes settles the places for both views. "Own arrangement in the
simple view" under "More" lets this page have places of its own; turned off again, it
goes back to those of the engineer view.

A widget with SQL of its own that uses a parameter is shown with the value chosen on
the page, or the parameter's default. Without a period
column it does not follow the period chosen here, and the tile says so.

## Settings and your data

### What happens to the data

"Hva skjer med dataene?" / "What happens to the data?" under Settings and Sources
says where the data is, who sees it, which language model is used and what it
gets, and how the data is deleted. The same text can be opened under the file
before it is uploaded, and under the choice of columns.

### Settings

"Innstillinger" / "Settings", under "More in havn" on the front page, has the language,
which follows the browser and not the workspace, light or dark, the size of the text,
which language model is used with its tokens this month against `monthly_token_cap`, and
the company's logo: a PNG or a JPEG of at most 1 MB. It is kept as `simple/logo.png` or
`simple/logo.jpg` and shown on dashboards, reports and PDFs.

### Language

Pick Norwegian or English under Settings, or in the engineer view under **Settings >
Language**. It is one choice for both views, kept in the browser. Until somebody has chosen, the simple view uses
`simple_view.locale` and the engineer view is in English. SQL, commands, names in the project, most messages from the
server and these pages stay as they are.

### Put a figure together yourself

"Sett sammen et tall selv" / "Put a figure together yourself" makes an answer
without the language model: choose a number, what it is split by, the period and
which names to keep. The list has the numbers of earlier answers. "Flere felt" /
"More fields" adds the amounts and the number of rows of each table in the
connected sources, with the columns of the tables they point to, such as the name
of an account. When such a figure is saved, havn writes the table with those
columns as a view, `transform/silver/<table>_fields.sql`, and the number as a
metric in `metrics/`.

### Our rules

"Våre regler" / "Our rules" is behind the settings. Anyone may read it, and
whoever may change answers may change it:

- **Words.** What a word means in the company, such as "Overdue: not paid 14 days
  after the due date". The language model gets the words with every question, and
  says in the answer which rule it followed. A ready question that a word is
  about is planned anew. Answers that are saved are not changed.
- **Account groups.** A name and the accounts it holds, `5000-5999, 7100`. An
  account can be in one group. The accounts of the books are listed by name
  under each group, and so are the ones in no group.
- **The first day of the week.** Numbers per week and weekdays in charts follow
  it. An answer that adds up weeks inside its own calculation does not, and is
  listed there.
- **Payments.** Whether a payment counts against the invoice it was posted on, or
  against the customer's oldest invoice first. It decides what is overdue, not
  what is owed in all. A change is said under the numbers it concerns.
- **Locked months.** The figures up to and including the chosen month stand still
  in answers, dashboards and reports. The rows those months have in the models
  behind the saved answers are copied to `_havn`, and masks and row policies
  hold for the copy. When something is posted there later, the answer says what
  the number would have been. An answer without months, such as who owes now, is
  not locked, and neither are tiles written in SQL. Unlock to let the figures
  follow the books again. If somebody is to be deleted from the data, unlock and
  lock again, or the copy still has them.

An administrator also chooses there the smallest group that is shown, and
whether every plan is shown before it is calculated. Words and groups are in
`simple/rules.yml`, the week, the group and the plan in `simple/settings.yml`.

In a project with a Git repository a saved answer is committed at once: only the
files the answer wrote, in the name of whoever saved it. A file under `simple/` or
`orchestration/` that somebody had changed and not committed is left to them.
"For whoever maintains havn" on the same page turns it off (`commit_answers: false`
in `simple/settings.yml`). Files that go away when an answer is replaced are not
committed.

### What havn should remember

Notes guide Claude in everything it does here. They are ordinary lines of text that
you write, change, pause and delete yourself, under Settings in both views. There
are two lists:

- **For everyone**: what holds for all, such as "leave internal customers out of
  revenue" or "we say order intake, never sales". Those who may change answers
  write them. Others can suggest one, and it waits until somebody accepts it. The
  notes are in `simple/notes.yml` in the project, with who wrote each and when, so
  Git has their history and an engineer can edit the file.
- **Only for you**: how you want your answers, such as "short answers" or "I look
  after Bergen". Nobody else sees them, administrators included. They are in
  `.havn/wizard/notes.json` on the server, and not in the project's files.
  Whoever can read the server's disk can open that file.

Without accounts there is one list.

When you correct an answer in a way that will come up again, such as "no, without
VAT", the page asks whether havn should remember it, with the text ready to edit
and a choice of everyone or only you. Nothing is remembered without a press. An
answer that follows a note says which, with a link to it.

A note of your own never changes what a number means, or two people would get two
numbers for one question. When one would, it is not followed, and the page
offers to make it count for everyone. What is written with an answer and read by
everybody, such as its explanation and meeting reports, follows only the notes
for everyone.

A ready-made question is planned anew when a note for everyone is about it.
Answers you have saved stay as they are.

### Descriptions of tables and columns

Claude goes by what is written of a table and its columns before what their names
suggest. It reads `@description` and `@col` in a model's file, and the
descriptions of loaded tables in [`sources.yml`](sources.md). This holds for
questions, dashboards, reports, exports, lists of rows and the agent in the
engineer view.

## How an answer is checked

To calculate and check a number, havn writes its models and metrics in the
project and builds their tables. They are a draft until somebody keeps the
answer: a question that is dropped has its files and tables removed, and one
nobody came back to is removed after 14 days. The files stand beside their
tables all the time, because the masks on a table follow from its model. The
last step says how many files were written, for those who may open them.

An answer is shown only after these checks have run on the real tables:

1. **It has rows.** The answer query returns at least one, and no number is
   empty on every one of them.
2. **The numbers match the rows behind them.** The 5 largest rows, 20 more and
   then the rest are recomputed from the underlying records, for up to two
   seconds. The check says how many it came to. The tolerance is 0.005. A share or
   a margin is recomputed as one sum divided by another over the same records.
   A figure that cannot be rebuilt from single rows, such as a median, is
   marked "not checked row by row".
3. **The total matches a control.** A control reads one source table, with no
   join, so it cannot share a faulty join with the models. For revenue it is
   the ledger's revenue accounts. When the source has a date, each month, week
   or quarter is compared too, and the check speaks of the one on the page:
   "Oktober 2026: begge gir −68 698,16". If a few of them differ while the total
   agrees, something has another date in one of the two, and the check is a
   warning that names the largest. If the control cannot be divided by date, the
   check says that the periods were checked together.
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

Two more are listed only when they find something: that a year was written into
one part of the calculation, so that the number will stop being right at New
Year, and that a bill was counted as overdue on the day it is due.

A check that failed and later agrees keeps a line about it: when it failed, when it
agreed, and whether the numbers were updated or the calculation was changed. The
same line twice on one order is said under the number as something to look at. It
is not corrected.

The checks say whether the numbers are worked out right from what was entered.
They cannot say whether what was entered is right, and the list ends by saying so.

### One name, several numbers

Every answer has models of its own, so sales from a shop and sales in the books
can both be called sales. havn matches the usual names in Norwegian and English
(sales, gross margin, cost of goods, gross profit, wages, result, outstanding,
overdue, costs, customers), reads the source and the accounts of each number from
its SQL, and reads the numbers for the same dates. No language model takes part.

- A dashboard and the front page have one line under the figures when a name
  stands for more than one number, with the numbers and the difference in it.
  A tile that is about a time of its own decides the dates.
- Somebody who changes an answer sees the line on the result, and can take the
  same change to the other answer.
- A meeting report says it in the later of the two sections.
- The page of an answer has it under "How it was calculated".

An answer also keeps a digest of each of its models from when its words were
written (`written_for` in the answer file). When a model calculates something
else later, "How it was calculated" says so, names the accounts that count now,
and offers to write the words, the checks and the rows behind again.

The other way round, one number saved under two names is told of too. When a new answer has the same numbers as one
that is saved, the page names the saved one before you save another.

### Names that look alike

A customer entered twice, as "BERGLI BYGG" and "Bergli Bygg AS", has what they owe in two places. An answer
with such names says which ones look alike, also before it is saved. "Count them together" writes the
change for you to send. Nothing is added together until you do, and nothing is changed in the source.

When one of them has the sales and the other has the costs, the calculation found the customer in two ways. havn then
works the answer out once more, and if it still is so, a note among the checks says that both lines may be wrong.

A press on a customer shows the invoices behind the number and, from Tripletex, how they pay: what is overdue now, how
many days late they usually are and when they last paid. Tripletex gives the date an invoice was paid in the
ledger, and havn finds it there.

### When the data cannot answer

The language model may say that the data lacks something the question needs, and
name one to four things it can show instead. The user sees the reason and picks
one, or writes something else. The choice is binding for the plan. This does not
count as one of the two questions the simple view may ask back.

The fifth check leads to the same question without depending on the model, and so
does a plan that does not pass its checks after the repairs. The model is then
asked for questions close to the one that failed, and the user can also try the
same once more. After the fifth check the user can answer that zero is right,
and gets the number with a warning. What could not be answered is written to
`inbox/requests.jsonl` in the registry.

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
plan the language model wrote gets two attempts at repair first
(`max_repair_rounds`). A control that
differs is shown on the answer with both numbers and the difference; a control
marked `strict`, or one that is more than a quarter off, undoes the build
instead. The user confirms the result before it
is saved.

A changed answer is built beside the one it changes, under names of its own, and
"Show the previous one" goes back. Confirming one removes the other. Cancelling
removes what the session built, and so does leaving an answer unconfirmed for 14
days. The language model is not told of an answer in other questions until someone has said
it is right. Files another answer or another model has come to
use stay, and so does a file someone has edited.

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
that are also invoiced. When a number adds amounts from two sources to each other, or
shows one in percent of the other, the user is asked before it is built, once per
question. Revenue per working hour, or sales less costs, counts nothing twice and is
not asked about. The question is triggered by the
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

Only equal parts of two periods are compared. When this year or this quarter is
not over, or the data ends before it does, it is held against the same months of
the other one, and the page says which: "January to November 2026 is compared with
January to November 2025". The same goes when the data begins inside one of them.
The month that is running is left out.
A number that stands at the end of each month, such as what customers owe, is not
added up: a quarter or a year shows its last month.
When no part of the two periods can be compared, such as for data with one row per
year, the page says so and shows no change and no parts.

When the tables hold it, the answer also shows which product group, customer or
channel moved the number, and the sentence at the figure names the largest one:
"Power tools moved it the most, going from 30.96% to 3.40%. What moved it most
there: Discount." The groups' effects add up to the same change; six are listed
and the rest are one line. Such an answer covers what the table it is read from
covers. The order lines of a webshop are not every sale in the books, and the
page says so. All of it is computed by the server, from the same query as the
answer, and again after every refresh. The model may write about it afterwards;
see [the text about an answer](#the-text-about-an-answer).

### Costs that are shared

Some questions need costs that belong to no single one of the names they are
about to be divided between them: customers, departments, projects, products or
anything else. That is done one way in the whole company. The first saved answer
that divides costs settles it, and the page says how, in plain words, under "Slik er det regnet ut" /
"How it was calculated". The usual way is by each one's part of all the income
of the month, so that what is not in the answer carries its own part.

The words are kept with the company's own rules under "Fordeling av
felleskostnader" / "Division of shared costs", and every later question gets
them. To divide in another way, press "Ask about it" and say how, or change the
rule. An answer that is saved already keeps the way it was made. A plan that
divides in another way without anybody having asked for it is sent back to be put
right. The language model writes the calculation, and the controls of the answer
check it like any other.

### Who, which and how much

A question of who or which is answered by names: up to five, or as many as were
asked for, each with the number that was asked for, and one line for the rest. A
question of how much is answered by the number. The language model says which of
the two a question is when it plans the answer. An answer from before that opens
with names when it is a list of a number of them, and else with the number. The front page, the answer's own
page, a dashboard, a report and a download show the same names and words.

A question that names no time is about this year so far, or the last twelve
months until March is over. The time is the end of the title, "Lifts with the most stops this year", where it can be
changed to the last twelve months, last year or all there is. A question that names
one (yesterday, last week, last month, 15 October) is about that time and no other,
and so is the text about it. When nothing is loaded for yesterday or today, the
newest day stands there under its own date, and the page says so. A dashboard can show
the answer for another period, unless its name says which time it is of, and a report
shows it for the report's period.

A chart by the day begins with the last 31 days. The others are a press away.

"Ask about it" on an answer takes a question, an objection or a change. The
language model first tells which it is, and takes it for a question when it is not
sure. A question or an objection is answered in words over the answer, which stays
as it is. The reply is written from the figures of the answer and how it is
calculated, without the hidden names, and every number in it is held against
those figures before it is shown. An order to change something works out new
figures. They stand beside the old ones, and you choose "Bruk" / "Use" or
"Behold" / "Keep". When a change was taken for a question, "Change the numbers after
what I wrote" is under the reply.

### What the model took for granted

An answer the language model planned lists its assumptions on the page, with one
line under them: "Claude made some choices to answer this. Ask again and the answer
may differ a little." A report says it once, under "About this report". Ready
questions and figures you have put together yourself do not have it.

### What you have asked before

"What you have asked before" is a closed line under the figures on the front page.
It has the last questions with their answers, whether they were saved or not. The same question again on the same day opens the answer that
is there. While one is being worked out the front page says so. "Undo" stands for a while after a question is stopped and after an
answer is deleted. A deleted answer is kept for 30 days in `.havn`.

### Every morning

A source is loaded every morning at 06:00 from the moment it is connected. When,
and how often, is changed at the source on the page "Data sources". Sources that are
loaded by one job share one time. A spreadsheet is not loaded by itself, and a
source that a job of your own loads keeps the time it has. Projects from before
this are left as they are. The page says so when no scheduler runs.

"Get it by e-mail every morning" in the menu of an answer sends it after the first
load of the day. The first one is sent at once, so that you see that it arrives.
The mail holds what the page says first, the names and numbers, and a link to the
answer. It is read with your own rights that morning, and
stops when you may no longer see the answer. When a load fails, the mail says that
the numbers were not loaded. It follows `reports.allowed_recipient_domains`.
"Settings" lists what you get, and stops it. "Få det på e-post hver morgen" / "Get it
by e-mail every morning" on yesterday's number sends that number, without an answer
having to be saved.

The account e-mail is sent from is filled in under "Innstillinger" / "Settings",
"E-postkonto" / "Mail account", by an administrator: Gmail with an app password,
Microsoft 365, or the server and port of another. A trial is sent first, and only
when it arrives is anything kept: the settings as `reports.smtp` in `project.yml` and the
password in `.env`. The connection is encrypted, unless the server is on the same
machine. Those who cannot set it up are not offered e-mail before it is there.

Under yesterday's sales stands what was left after purchase and freight, when the
web shop has both, and what the same weekday was last week. The front page says what
has moved since you last looked, for products whose own sales have changed. Wages and
rent move the rest a little every day, and that is not reported.

### Yesterday

The front page reads yesterday's sales from the web shop when there is one, and
compares them with the same day of the week in the last eight weeks. A question
about sales is read from what suits it, and the page says "in the web shop" or "in
the books" when the company has both. While yesterday is not loaded
from every source, the front page and an answer by the day say so, with when it
will be, and "Load now" loads the sources that lack it. Somebody who may load does
not have to press: opening the page starts it, once a day for each source that is
loaded by itself. "Updated" is when the
numbers were loaded, not when they were last worked out.

### Without network

The pages you have looked at, and the first answers on the front page, stay while
the page is open, with a line that says when the numbers are from. A question
asked without network is kept in the browser for up to 12 hours and
sent once when there is network again. "Do not send it" takes it back, and so does
signing out.

### What differs from the question

When the data cannot give what was asked, the plan says so in one or two
sentences ("The books have no cost of goods, so this is the operating margin").
They stand right under the number on the result, the saved answer and the first
page. What the answer takes for granted is listed on the same page.

What the user chose when asked is binding for the plan and for every later change
to it.

"Check again" on an answer runs the same checks on the tables as they are now.

When somebody changes a model or a metric behind an answer, its checks hold the
new calculation against the old one. A check that no longer agrees is then a
warning, and the first line says why. "Skriv dem på nytt" / "Write them again" on
the answer writes the text, the checks and the rows for the new calculation.

## Meeting reports

A meeting report puts several answers together for one closed period, for
example when an accountant goes through the month with a client. Open
**Reports** at the top of any page.

**Describe it.** Write what the report is to be about, for example "board report
on profitability for the third quarter". The language model suggests the period,
the title, the answers and their order. You see the suggestion in the form below
and change what you like before anything is made. A number the report needs that
you have no answer for is on the list as new, with how it is calculated. It is
built and checked when you go on, the way a question is. A number the data cannot
give is named with the reason. When you name no period, or one that is not over,
the form says so and which one it chose instead.

**Or set it up yourself.** Choose a month, a quarter, the year so far or last year. Only
periods that are over are offered, and the last closed month is chosen
already. Choose which answers to include and in what order. For the period,
each answer shows:

- the figure, computed again from the answer's own query. An average or a share
  is worked out over the whole period, not from other figures;
- the change from the period before and from the same period last year. When the
  data ends inside the period, the earlier one is cut to as many months. A
  comparison the data does not reach back to is left out, and so is the
  percentage when the earlier figure is zero or negative;
- a chart of up to 24 months with the period in colour, drawn as on the answer's
  own page, and ten rows, or as many as the question named, when the answer is
  split by something;
- how the figure was checked, or that it was not, for the period of the report
  where the control can be divided by date.

What customers owe, and what of it is overdue, is worked out as it was at the end
of the period, from the ledger and the invoices, when the two agree about today.
Any other answer without time in it is shown as it
stands, with the day it is about. For what is overdue that is the last date in the
data it is measured to, such as the latest invoice date. When the answer has no such
date, it is the day the data was loaded, and a draft names no day. An answer whose table has one row
per quarter has no figure for a single month, and the report says so.

**Or start from a dashboard.** "Lag en møterapport" / "Make a meeting report" under
"Mer" / "More" on a dashboard takes its answers, their order and its period. A
chart made in the engineer view comes along, marked as not checked.

**Shape it.** "Tilpass" / "Customize" under each part of a draft has the heading,
the explanation, the figure, the comparison, the note, the chart, the table and
which of its columns, a comment for each line, the checks and whether the part
starts on a new page. On paper a table has all its rows unless you take that tick
away. At the top you choose whether amounts have two decimals in all of the
report. An answer with a budget is compared with it.

**Look behind it.** Press a figure, or an amount in a table, to see the rows it is
made of, as they were at the end of the period. Press a heading to sort the table
while you read. Neither changes the report.

**Write on it.** There is a summary at the top and a comment for each answer.
Both are plain text and are saved as you type.

**Have a draft written.** **Write a draft** has the language model write the
summary and a comment for each answer, from the figures in the report. A report
that was described, or made by a schedule, comes with drafts. The figures
themselves are always calculated without a model.

- A draft stands in the ordinary box, marked with who wrote it and when. It is
  not in the report or on paper until you use it or change it.
  **Prepare** asks what to do with the drafts that are left.
- It never replaces what you wrote. In a box with your own words, a suggestion
  comes under them, and you choose which to keep.
- havn checks a draft like [the text about an answer](#the-text-about-an-answer).
  Every sentence names the figures it rests on, those in a comment from its own
  section, and is held against them and read by a second model. A sentence that
  fails twice is left out. When the check itself cannot be made, there is no
  draft, and you can ask again.
- A section gets no draft when a check of its number does not agree, when it is
  built on a column hidden from the model, or when you are not allowed to see
  all of it. The page says which.
- When the figures change, a draft from the old ones is no longer shown. That
  goes for every figure it was written from, also those the page does not show,
  such as which customer moved most. A text you took over is marked as older when
  the figures on the page have changed.

**Prepare it.** A draft reads the figures again each time it is opened.
**Prepare** freezes the figures and the text. After that the report does not
change when data is refreshed. **Prepare again** opens it as a draft with
today's figures; the prepared one is kept until the new one is
ready. Figures are read as the person who prepares the report. If a masking or
row policy limits that person, the report says that something may be missing.

**Download as Excel** gives a sheet with the overview and one for each part.
**What moved a figure.** When new data has changed the figures of a prepared
report, "Se hva som er endret" / "See what has changed" under its title lists the
vouchers that did it: the amount each had in the report, what it is now, and the
difference, the largest first. A voucher that was moved from one account to
another is there twice, once on each. A reopened report has the same list, and so has a
version that was prepared again, against the one before it. The list needs a
figure that is a sum of rows with a voucher, invoice or order number, and a
report prepared with 0.9.6 or later. People a policy keeps rows from do not get it,
and it is not on shared links.

**A load that failed.** A report cannot be prepared while the last load of a
source behind it has failed. The draft says which source it is and from when the
figures are. Load it again under Data sources.

**Earlier versions** at the bottom opens the report as it was each time it was
prepared. A report that was prepared again says which version it is and when the
first one was prepared. In a draft, "Endret siden den som ble
klargjort" / "Changed since the one prepared" lists the figures that moved, from what to
what.

**The month.** A draft about a month that is over and not [locked](#our-rules)
says so by **Prepare**, with a button that locks it for everybody.

**Print or save as PDF** opens the browser's print dialog. The page is laid out
for A4, in light colours and without buttons, with company, title and period on
every page. Chromium browsers add page numbers. havn itself does not write the PDF.
Two short parts can share a page, a small table stands beside its chart, and checks
that agree are said once under "About this report". The numbers behind the charts stand at the end, written as in the chart, with a total
where they add up. A table from a dashboard shows its first ten rows in its part, and
all of them at the end, up to 500.

**Have it made automatically.** Under a report, choose a day of the month and a
time. havn then loads the sources, builds the models and puts a draft for the
last closed period on the front page as "Ready for review", with texts drafted
by the language model when there is one. They are written from the figures as
the person who made the schedule sees them. Nothing is prepared by
itself. If the load fails, the draft still comes, and says that
new data was not loaded and which date its data has. Such a draft has no texts
until you ask for them. This is a job in
`orchestration/` named `simple-report-...`, and it needs `havn serve
--schedule`. There is no e-mail.

Reports and comments are in the warehouse (`_havn.meeting_reports`,
`_havn.meeting_schedules`), not in project files,
because they hold the company's figures. They are in `havn backup`.

## Compare two lists

A bank statement and the bank account in the books should come to the same. **Compare two lists** under
**More in havn** on the front page says why they do not. Choose two lists and a month. The page opens on the
bank account with the most postings and the list that has most of its amounts.

A list is anything with a day and an amount:

- an account in the books that stands for money somewhere else: 1500 to 1599, 1900 to 1999 and 2400 to 2499
- a table from any other source, such as a bank statement uploaded as a spreadsheet, or the payouts from a web shop

havn puts together, the surest first: the same reference and amount, several lines with the same reference and the
same sum, the same amount up to five days apart, a line and its reversal, and one amount that is the sum of several
on the other side. When several lines could make up an amount in more than one way, they are left for you.

The page shows what the lists come to, the difference, and the lines behind it:

- what is **missing** from each of the lists
- what is there in both, but **in another month** in the other list
- what is there in both **with another amount**

These add up to the difference, to the øre. A press on a line from the books opens the voucher. When one of the
lists stops before the month is over, the page says on which day. When one has money in as a minus, its
amounts are turned.

Nothing is changed in the books or in the lists. The page compares one month at a time. It does not carry over what
was open from the months before, and the opening balance is not counted.
No language model is used. Amounts and texts a reader has no access to are not shown. The lists they compared
last are remembered in their browser.

Two lines with different amounts are the same payment when they have the same reference, or when at least three payments
have had the same share taken off, up to a tenth, as when a card company keeps its fee. A payout that covers the sales
of several days with a fee taken off is not put together with them. Both are shown as missing.

## Cash flow for the coming weeks

**Cash flow for the coming weeks**, under **More in havn** on the front page, says what the bank is likely to hold at
the end of each of the next thirteen weeks. It opens with the week there is least, and warns when that is below zero
or close enough to it that the usual miss could take it there. A press on a week shows what it is made of and how each
part was counted.

The page needs a ledger with the bank accounts (1900 to 1949) and at least three months of it. It counts from the
last day money moved in the books, like this:

- **Invoices you are owed** are expected on the due date plus the days that customer usually takes. One that is more
  than 60 days past that is not counted on, and is listed at the foot of the page.
- **Bills in the books** that are not paid are expected after the days you usually take.
- **VAT and payroll tax** are what has built up in the books, on the day it is due, when that is how you have paid it.
- **Everything else**, and what usually comes on top of the invoices and bills, follows the last year: the average of
  the months and the same month last year, half of each. Wages follow the same month last year and how they have changed
  since. What is paid every other month or every quarter is expected that often. With less than a year of books, the
  last three or six months are used.

Money is not expected on weekends and Norwegian public holidays. Buying equipment, new loans, dividends and other
movements with the owners happen once, and are not expected again. Add those you know of with **Add something the books
do not know of**. It takes the right to change answers, and everybody who sees the page sees it.

The page also says how far off it usually is. havn runs the same count from earlier days in your own books, holds it
against what came, and shows the miss that half the tries were above. What happens once is left out of that, so a
large purchase nobody has added comes in addition.

No language model is used, and nothing is changed in the books. Somebody who may not see the amounts in the ledger sees
nothing here, and a customer's name that is hidden is left out.

## Exports

An export takes data out: an Excel file, a PDF, a CSV file, a picture, a web
page, or a delivery to another system. Open **Exports** under
"More in havn" on the front page.

**Describe it.** Write what you want out and in which form, for example
"every customer with this year's revenue as an Excel file, sorted by revenue"
or "a PDF for the board with revenue per customer". The language model writes
the export from the names of your tables and columns.

**Look at what it makes.** Before anything is saved you see the result: each
file with its name, its number of rows and its first 20 rows, a PDF, picture
or web page as it looks, and what would have been sent elsewhere. Nothing is
saved or sent at this point. "Change" takes what you want different, in words,
and shows the result again. An export that stops in the preview goes back to
the language model with the error, twice at most.

**Save it.** "Save and run now" stores the export and runs it once. If it
needs a key for another system, you are asked for it in a form; it goes
straight to the project's secrets. Then choose how often it runs: every
morning, every Monday, the first of each month, or only when you ask. A
schedule needs `havn serve --schedule`.

Each export has a page with when it last ran, the files of the last run to
look at or download, how often it runs, **Preview**, **Run now**, **Change the
export** and **Remove the export**.

What you never see here is code. The export is a Python script in `export/`,
written as in [Export Scripts](pipelines.md#export-scripts), and the schedule
is a job in `orchestration/` named `export-...`. **Open in the engineer view**
opens the script in the editor, where it is changed by hand and previewed with
the same button. A script someone wrote there shows up here like any other.

This is the one place where the language model writes Python that havn runs.
It never runs inside the server: every preview and every run of such a script
happens in a separate process without the server's own secrets, and it is
previewed, with no network and nothing saved, before it can be stored. The
script is written to `export/` with an entry in the audit log.

## The language model

The ready questions need no language model, and get a text about their numbers
when there is one. Neither does connecting the sample
sources, refreshing and checking an answer, or making a dashboard from a ready
set. A model is used for these things:

| Purpose | When | Model |
|---------|------|-------|
| `route_source` | The user types where the data is, instead of picking | router |
| `route_question` | The user types a question, instead of picking | router |
| `build_plan` | No ready question fits, or the user asked for a change | builder |
| `repair_plan` | A plan the model wrote failed a check, or questions close to one that failed are needed | builder |
| `plan_dashboard` | The user describes the dashboard they want, or what to change on one | builder |
| `explain_answer` | An answer is calculated, or its text is written again | builder |
| `answer_about` | The user asks about an answer, and nothing is to be calculated | builder |
| `find_findings` | A question is answered in words | builder |
| `look_through_rows` | The user has it look into rows that wait, or a scheduled load brought new ones | builder |
| `check_text` | Before a text or a draft is shown: does each sentence follow from the figures | router |
| `check_hidden` | When a plan is made over tables with a hidden column: does it say that such a column is not there | router |
| `plan_report` | The user describes the meeting report they want | builder |
| `draft_report` | The user asks for drafts in a report, or a report that was described or scheduled is made | builder |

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
  provider: agent           # agent = Claude Code (the default here), anthropic = API key
  wizard:
    router_model: claude-haiku-5-5
    builder_model: claude-opus-5-5
    router_effort: low      # how long the model thinks: low, medium, high, xhigh or max
    builder_effort: low
    router_timeout: 60
    builder_timeout: 300
    builder_max_tokens: 12000
    max_repair_rounds: 2
    sample_rows: 5
    monthly_token_cap: 0    # 0 = no cap
    share_results: true     # false = no lists of values, no lookups, no figure of an answer sent, and no text about it or in a report
```

The simple view uses Claude Code, with its own sign-in on the server, when
`project.yml` names no provider. An `ANTHROPIC_API_KEY` in the environment does
not change that, and Claude Code is started without it: a key is used only with
`provider: anthropic`. (`havn ask` has a default of its own, see
[Ask](ask.md).) When Claude Code is not installed or not signed in, the simple
view says so. It does not go on to another vendor's tool; name one with
`provider: codex` or `provider: gemini`, and the models with `router_model` and
`builder_model`.

`router_effort` and `builder_effort` say how long Claude Code lets the model think
before it answers. The model and the effort of the builder can also be chosen under
Settings, in the simple view and in the engineer view under **Settings > Language model**;
the next question uses them. Both efforts are `low` until then: every plan is checked against the data
whatever the level is, and a higher one mostly makes people wait. A plan that has
failed twice gets its last try at `medium` or more. The settings are only for
Claude Code, and `havn ask` and the agent in the sidebar do not read them.

`monthly_token_cap` counts the wizard's input and output tokens over the
calendar month. At the cap, typed questions stop working until the next month;
the ready questions, refreshes and existing answers carry on. `havn ask` and the
Ask page are not counted here; they have a limit of their own,
`ai.ask_monthly_token_cap` (see [Ask](ask.md)).

### Looking in the data before planning

To plan an answer, the model has to know which accounts, categories, channels and
periods there are. It gets a chart of accounts and other small tables whole, and in
larger tables the values that repeat, with the number of rows that have each. For
most questions that is enough.

When it is not, the model asks before it plans. It may ask for the result of a
query, or for the description of a table, a model or a metric in any layer: its
columns, its SQL, what it is made from and what reads it. The progress list then
says "Looking in the data" and what for. The same goes for each number of a
described dashboard, and for a plan that failed a check.

havn runs the query, not the model:

- One read-only `SELECT` on the workspace's own tables. Writing, files, settings,
  network, the catalog, `_havn` and functions defined in the project are refused.
- It runs as the user who asked, with their masks and row policies.
- At most 60 rows come back, and a query is stopped after 10 seconds.
- Up to four lookups at a time, five times for a plan and twice for a repair. After
  two and a half minutes nothing more is looked up.
- Values come back from visible columns only. A hidden name comes back as a stand-in
  such as `[customer_name 1]`. A query that filters on a hidden column, joins it with a
  visible one or makes as many rows as a hidden number says is refused with the reason.
  Two hidden columns, such as a customer's name in two tables, can be joined. A plan may not contain a stand-in.

What came back is not stored. The session keeps the queries, and runs them again
when the plan is changed or repaired. Every extra round is one more `build_plan` or
`repair_plan` call, counted towards the monthly cap.

### The text about an answer

When a number has been calculated and checked, the model writes one or two
sentences that answer the question it was made for. They stand under the number,
marked with who wrote them and when.

havn does the arithmetic. It sends a list of figures: the number, the change from
the period before and the year before, the customers, products or accounts that
moved it most, how many periods in a row went the same way, the year so far against the same months last
year, the largest rows and their shares, what moved most, and for a "why did it
change" question what each part did to the change. Each figure has an id, what it
is, whom it is about, its period and its kind (money, percent, points, count or
days). The model is told to calculate nothing, and gives each sentence with the ids
of the figures it rests on.

The text is then checked twice before anyone sees it. First by havn, which holds a
sentence against the figures it names and no others:

- Every number must be one of them, or one of them rounded, in digits or in words.
  The unit must fit: a percentage is not kroner, and days are not customers.
- Every month, quarter, year and name must belong to one of them. A number that
  stands with a month or a name must be that month's or that name's.
- A change may not be said to go the other way in the most common words for it.
- "Because" and the like are stopped, except when the figures say what the change
  consists of.
- When the number covers a part of the company only, such as the web shop, the first
  sentence must name that part. (Answers made before this are not marked with it,
  and only the second check looks at it.)

Then the router model gets the figures and the sentences that are left (the purpose
`check_text`), and says of each whether it follows. It looks for what a program
cannot see: a cause or a forecast, "nearly all" for a third, the best month called
the weakest, one customer's amount given to another. It gets the same figures from
the same columns as the first call and nothing more, and is recorded in the same way.

A sentence that fails is sent back once with the reason. If it fails again it is
left out, and if it was the first sentence the whole text is. When the second check
cannot be made, because the model does not answer or the monthly cap is reached, the
text is not shown: the page has havn's own sentence, and the text can be asked for
again. If that happens on the second round, what passed the first is kept.

This catches nearly all of what is wrong, and not everything. The second check is
made by a language model and can miss a sentence, or refuse one that is right. The
number, the chart and the checks on the page are havn's own.

The text belongs to the figures it was written from. When they change, the page
shows havn's own sentence and offers to have the text written again. A user who
updates the numbers on a page that had a text gets a new one without asking.
Without a language model, past the monthly cap, with `share_results: false`, or
for a person whom a masking or row policy limits, the page shows havn's own
sentence. There is one text per language, stored with the answer's checks in
`.havn/wizard/checks/`, with the stand-ins in place of hidden names.

## What the language model sees

Whatever is listed here goes to the provider set under `ai:`. With a hosted
provider, it leaves the machine.

**Always sent:** the text the user typed, the names of sources, tables, columns,
models and metrics, the descriptions of tables, models and columns, the metrics'
formulas, the notes for everyone and those of whoever asks, and row counts. A
name in a note that is hidden from the model is sent as "(hidden)". Column names are sent for hidden columns too. A change also sends the
plan of the answer it changes, with its SQL. When a table has hidden columns, their
names and the sentences of the plan are sent once more, to find a sentence that says
such a column is not there. A repair sends the plan the model
wrote and the names and outcomes of the checks it failed, and for a failed link between two sources how many rows
matched. A described dashboard sends the titles and descriptions of the saved
answers and the ready questions, and no numbers. A change to a dashboard also
sends its name and period, and the title, description, form, length of time and
width of its tiles. SQL and text from the engineer view are left out. A described meeting
report sends what a described dashboard does, with today's date and the periods it
can be about. Each new number is then
planned as a question is, and sends what a question sends.

A described export sends the text, today's date, the names of the tables with
where they were loaded from and the names of their columns, the names of the
stored keys, and which libraries are installed. A change to an export also
sends its script. When the script stops in the preview, the error and what it
printed are sent back with the values of hidden columns and of `.env` taken
out. No rows of a file it made are sent.

**For a column marked visible:** its type, share of empty values, number of
distinct values, up to `sample_rows` example values with text cut to 80
characters, and the lowest and highest value if it is a number or a date. With
`share_results` on, also which values there are: a table of at most 500 rows and
1,000 values is sent whole, and in a larger one a column of text or whole numbers
whose values repeat is sent as a list of up to 100 values, or the 15 most used.
Keys (`id`, `..._id`) are not listed.

**What the model looks up,** when `share_results` is on: the result of its queries,
by the same rules as the figures of an answer below, and the SQL, descriptions and
metric definitions it asks for. Those are sent as they are in the project's files,
with the values in `.env` removed.

**For a hidden column:** its type, share of empty values and number of distinct
values. No value from it.

**The figures of an answer,** when `ai.wizard.share_results` is on, for the text
about it and for the drafts in a meeting report: the number per period, the largest rows, what havn calculated from
them, and the last date in the data when the answer is measured to it. The same figures go to the model that checks
the text, with the text. A figure is sent only when every column it is made of is visible, whatever
it is called in the answer, and a count of rows is sent, unless a hidden number decides
how many there are. A visible column that has to equal a hidden one is treated as hidden. A hidden name is
replaced by a stand-in such as `[customer_name 1]`, and havn puts the name back
for the reader. The model never gets the list of which is which. An answer the
user asked to have for one hidden value, one customer for instance, is sent as
the figures of that answer. A meeting report also sends its title, its period and
what the user wrote when they described it, but not the company's name, and not
the summary or comments anyone has written.

**Never sent:** the rows behind a number when someone opens them, passwords, API keys, and anything else
in `_havn` or in `.env`.

The rules behind that:

- A column is hidden until someone has decided otherwise. A column that turns up
  in the source later is hidden until someone looks at it.
- After a source is loaded, the user sees every column with a suggestion, and
  decides. Columns that look like personal data are suggested hidden: names,
  contact details, addresses, national identity numbers, bank accounts, pay, and
  free text. In a table with an employee, so are absence and health, and in a
  table that names persons in another way, absence and illness. A column with
  nearly the same name as a hidden one on another sheet of the file is
  suggested hidden too, and so is one that got a new name in the next file. The
  suggestion is made by plain code on the server. It is a guess, and the page
  says so.
- `name` on a customer table is suggested hidden, because a customer can be a
  person. `name` on a table of products, accounts or organisations is not.
- A model's column follows the columns it is made of, by
  [column lineage](lineage.md). It is visible when all of them are, and hidden
  when one of them is hidden, so nobody is asked about the same thing twice. A
  column havn cannot follow is hidden until someone has decided.
- A masking policy or `@pii` that an engineer made wins, on the column itself or
  on one it is made of: the column is hidden from the model even when it is
  marked visible, and the column page says so.
- Example rows are read as the role `ai`, so row policies apply.
- Database errors can quote a value. Quoted text that is not a known name, and
  any run of six or more digits, is removed before an error is sent. Of an error
  raised while reading rows, only its kind is sent.
- Every call is recorded in `_havn.ai_calls`: when, who, which model, how many
  tokens, and which visible columns had values in it. The prompt itself is
  stored only as a hash.

Hidden columns are still loaded. Each source's choices can be changed later
under **Data sources**.

### Who sees a hidden column

Turning a column off hides it from the language model. The column page also says
of each hidden column whether people see it in the simple view:

- **Not shown to anyone.** On answers, the rows behind them, dashboards, reports
  and exports its text stands as stars and its numbers as nothing. Different values get
  different stars, `*** 3f9a1c2e`, so a count of people and a sum per person stay
  right without naming anybody. The stars change when havn restarts.
- **People see it.** Only the language model does not.

havn suggests that people see the names, contact details and free text of
customers and vouchers, because a list of who has not paid is of no use without
them. Everything in a table about persons is suggested shown to nobody: one with
employees, pay, absence, health or birth numbers. So is a column a person hides
without a suggestion. Choices from before this follow the same rule.

- The plan of a question that uses columns nobody sees says so first, and names them.
- On an answer with such columns you can press **Show hidden values**. It lasts
  until you leave the page, and is never in the file you download.
- The language model is told that nobody will see the column, and plans around it.
- When every number of an answer is hidden, its page and its tile say who hid them.

### Groups of too few people

When an answer rests on a table about persons with a column nobody sees, the
number of a group of fewer than five people is not shown: "Too few to show". If
the total would still tell it, the next smallest group is left out too. It holds
on answers, dashboards, reports and in the files made from them. A control of such
an answer says whether the two sides agree, without the figures. It holds for a number put together by hand as
well. It does not hold for SQL in the engineer view, nor for an export, which
get the rows with the hidden columns masked.

The same rule covers the other ways to one person's number:

- **The rows.** They are opened only when each row is about enough people. A total
  for forty has forty rows of one person each, so they stay closed.
- **The filter.** A filter that keeps some of the small groups and leaves out others
  gives no number, as the total with and without them tells it.
- **Largest and smallest.** The most days anybody was ill is somebody's own number.
- **Lines of stars.** A line for each hidden name is about one person.

Pay and absence are among the columns havn suggests hiding, in any list that names
people or what they are paid.

havn counts the persons in the tables about them, by the hidden column that says
who somebody is, and follows the SQL of the models from there to the answer. A
table with one row per department is counted by the persons it is made of. When a
number rests on fewer of them than its group has, those are the ones that count. When
it cannot be told how many they are, no number is shown: no column says who
somebody is, a table is made by Python, or the SQL cannot be followed. Answers
about customers and other things are not affected.

Nor is work counted this way when the number is about what the work was done for.
What was earned on a job, or the hours on a customer, is shown though only two
people did it. It holds when the timesheet says on each row which job, order,
project or customer it is for, and the number is split and filtered by nothing
that is said of a person. Hours per position, pay and absence are still held back.

An administrator changes the number under **Our rules**. It is `smallest_group`
in `simple/settings.yml`, and 0 shows every group.

### A hidden column is masked in the engineer view

Turning a column off also makes a [masking policy](masking.md) for it. It is on
the **Masking** page like any other, where it says "Set in the simple view", and
it follows the column into the models made from it.

- Outside the simple view the column is masked as well: in queries, the table
  browser, dashboards, exports and the API. Change the method on the Masking page.
- The assistant in the sidebar and [MCP](mcp.md) read it masked too.
- Text is replaced by `***`. Numbers and dates become empty.
- Turning the column on again removes that policy. A policy an engineer made is
  never changed or removed from the simple view, and applies there too.
- If the policy is deleted on the Masking page, the column is undecided again:
  still hidden from the model, and the simple view asks about it.
- Removing the source removes its policies with it.

An editor whom the policy applies to is a governed user, so their scripts and
notebooks run as [Governance](governance.md) describes, and they cannot open the
sidebar or download the whole warehouse. Exempt the role `editor` on the Masking
page if that is not what you want.

## The registry

The registry is a directory that holds what the simple view has learned:

```
playbooks/              ready questions, offered to every workspace that has the data for them
inbox/playbooks/        candidates, offered to nobody
inbox/requests.jsonl    sources and questions it could not handle
```

It is at `.havn/registry` in the project. Set `HAVN_REGISTRY_DIR` to share one
directory between workspaces. Git leaves out `inbox/` wherever the registry is.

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
