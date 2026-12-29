# Published dashboards and scheduled reports

A dashboard can be read by people who never open the editor: as a read-only
page behind a link, inside another site, or delivered to their inbox or Slack
channel on a schedule.

Everything a viewer sees runs through the same governed read path as
`/api/query`: read-only SQL validation, column masking for the identity the
query runs as, the per-role query timeout and post-query masking. Viewers
never send SQL. They see the results of the dashboard's saved widget
queries, filtered by the dashboard's declared filters.

## Charts

The dashboard editor, published and embedded pages, the query page, **Ask**
and the simple view draw charts with one library, `frontend/src/charts`. A
saved chart looks the same in all of them.

* A new widget gets the form that suits its result: a line for dates, columns
  for names, horizontal bars above 12 names, points for two numbers. Choose
  another form and that choice stays.
* The numbers of a chart share one axis. The exception is **Combo**: when its
  columns and its line differ too much in size, each gets a panel of its own.
* Point at a mark, or move with the arrow keys, to read the exact numbers.
* Eight colours are given out in a fixed order, and a widget can set its own per
  series. They change with the light and dark theme.
* **Text size** in the style panel of the widget editor makes the text of a
  chart small or large: the axes, the numbers at the marks, the legend and the
  names beside lying bars. A KPI card has its own. Tables keep their size.
* **Export chart** on the query page saves a PNG or an SVG in the colours of
  the theme.

Scheduled reports are rendered on the server and draw a simpler chart of their
own; see [Scheduled reports](#scheduled-reports).

The widget editor is in English. For someone who has chosen Norwegian in the
simple view it is in Norwegian.

**Numbers and dates** are written the same way for a chart, a KPI card and a
column of a table. Choose a ready format, a currency or a percentage, or "A pattern
of your own" as in a spreadsheet: `#,##0.0`, `0%`, `#,##0;(#,##0)`. "Shown in"
writes numbers in thousands, millions or billions and says so in the title, unless
the title does already. A date can be spelled out: `DD.MM.YYYY`, `MMMM YYYY`,
`Q YYYY`. A table has this under "Format of the columns".

**Colours stay with their names.** When you save a chart, the names it shows keep
their colours, also when a filter takes some of them away. Where each bar has a
name and one number, "All bars" sets one colour, and single bars can have their own.

**An axis** has its own way of writing numbers, names that stand slanted or upright,
and a logarithmic scale, under "Axis Configuration". A stacked chart can have the total
over each bar.

**A column of a table** has its name, side, width and a bar behind its numbers under
"Format of the columns". The table as a whole can have a colour for its heading and
for every other row. The simple view, paper and links draw the same.

**Press a name in the legend** to hide it or show it again. Press it twice to see it
alone. It is for the one who looks and is not saved.

**The legend** can stand above, below or beside the chart, and shows every name.
"Data Labels" can put numbers on some of the series only. "Box at the pointer"
decides what it says at a mark, and can hold columns that are not drawn.

**A KPI card** has a size, a position, a background and a colour of its own. "Lower
is better" makes a rise red and a fall green.

**A waterfall** starts from the ground with a first bar that is called a total
or a result, and ends on one the same way. Tick others under "Show as a total" in
the widget editor, such as gross profit in the middle of a bridge.

**A note** can be plain text on the page: "Without a box around it", with a size,
a colour and a place of its own. A picture can stand without a box too.

**Click filters add up.** Press March in one chart and a customer in another, and
the rest shows that customer in March. Each has its own button in the filter bar to
let go of.

**A press reaches charts on other tables** along the [relations](#relations-between-tables)
of the project. A chart that cannot follow says so and why.

**What can be done with a mark** is on the card that comes up with the other mouse
button, with the menu key or Shift+F10, or when a finger is held on it: show the
rows behind it, show only that on the page, or open another page with it. The same
card comes up in the simple view when a mark is pressed.

**The colours of a rule** in a table are the ones you pick, one behind the number
and one for the number itself.

## Filters

**Filters** in the **⋯** menu holds the filters of the dashboard. Each stands in the
strip over the page or **on the page**, where it is moved and sized like a chart. It
can be shown as a list that opens, as a button for each value, as an open list, or as
a slider for dates and numbers. It has the colours of the dashboard, and the simple
view and published pages show the same one.

**Starts with** is what the dashboard opens with: a value, or for dates a period that
moves with the days, such as "This year". A reader can change it or choose everything,
and a link keeps what they chose. Reports, links and printed pages say what is chosen.

**Which figures follow** lists the charts. Untick those the filter is to leave alone.
They say so under the title when something is chosen.

The slider goes from the smallest to the largest value of the column. Where the data
has one row per month, it goes month by month.

## Relations between tables

When somebody presses a customer in one chart, the charts on other tables show that
customer too, if havn knows how the tables belong together. **Relations** in the
**⋯** menu lists what it knows. "Look for relations" suggests more, from the joins
in your models, from columns with the same name and from what the columns are made
of. A suggestion says how many values it was tried on and how many were not found.
Nothing is on before somebody turns it on.

They are kept in `relations.yml` in the project, which can be edited by hand:

```yaml
relations:
  - many: silver.invoices.customer_id
    one: silver.customers.customer_id
    active: true
columns:
  gold.sales.buyer_name: silver.customers.name
```

`many` is the table with many rows for each, `one` the table with one row for each.
`columns` says that a column is another table's column under another name. havn
writes the file again when a relation is changed on the screen, and comments of your
own are not kept then.

* A choice goes from the one side to the many, also through a table between. It does
  not go back: the list of customers stays whole whichever invoice is chosen.
* Where two ways lead to the same table, none is used. Turn one of them off.
* A table that is already added up, such as revenue per month, has no customer in
  it. havn then runs the model's SQL again for that customer alone, but only after
  it has seen that the parts come to the same total as the table. An average, a
  largest or a budget cannot be split so, and those charts say why.
* When some of the rows name no customer, such as wages among the costs, a total
  from an added up table does not follow.
* Masks and row policies hold for whoever looks. Nobody can filter by a column they
  may not see, also not through another table.

## Places, tabs and undo

Both views have one layout. Where a card stands, how large it is and which tab it is
on is the same in the simple view, unless **Own arrangement in the simple view** is
turned on there. A card that is moved takes the place where it is put, and the others
make room. Undo and redo are kept on the server and go for both views.

Deleting a tab deletes the cards on it, and undo brings all of it back. A card whose
tab is gone is listed under the toolbar while editing, to be put on a page or deleted.

**Preview** in the widget editor runs the draft through the same code as the dashboard,
with its period, filters and parameters, so the number is the one the page will show.

**I have checked the numbers** in the **⋯** menu puts your name and the date under the
dashboard. It is taken away when a query, an answer, a metric or a model behind it is
changed.

## On paper

**Print or save as PDF** in the **⋯** menu, or Ctrl+P, shows the sheets first: the
dashboard on one page, or readable over several, with the tables in full at the end.
It is the same in both views, on published pages and on links. See
[On paper](simple-view.md#on-paper).

## The address of a dashboard

An open dashboard has an address of its own, `/data/dashboards/<id>`. It can be
bookmarked and sent to a colleague, a reload keeps the dashboard open, and the
browser's back and forward move between the list and the dashboards you opened.
Closing the dashboard returns to `/data/dashboards`.

While a widget is open in the editor the address ends in `?widget=<widget id>`,
and opening such an address opens the editor on that widget.
`/data/dashboards/<id>?edit=1` opens the dashboard in edit mode.

## In the simple view

Where the project has the [simple view](simple-view.md) on, **Show in simple
view** in the toolbar of a dashboard, and in the menu of its card in the list,
opens the same dashboard at `/simple/d/<id>`. The simple view links back with
"Edit in the engineer view". Both views read one dashboard, so a change in one
shows in the other. [Simple View](simple-view.md#in-the-engineer-view) lists
what carries over and what does not.

A widget that shows a saved answer or a metric is read over the dashboard's
period, or over a date filter when one is set. A chart along time shows that on
its axis. A split with no time in it, such as revenue per city, says in its
title bar which dates it is added up over.

### The period of a dashboard

A dashboard with a widget that follows a period has a **Period** menu in its
toolbar: the last 12 months, this year, last year or all time. The simple view
reads the same widgets over the period chosen there, which can also be a single
year, quarter or month.

A widget with SQL of its own follows it when it has a period column. The widget
editor has **Dashboard period** for that: in the visual builder a menu of the
table's date columns, in SQL mode a field for the name of a date column in the
result. A new widget on a table with exactly one date column gets it filled in;
a column that only says when a row was loaded is not counted. The rows are then
narrowed to the period on that column before the chart is drawn. "Does not
follow the period" leaves the widget as it is whatever period is chosen.

In a query with several steps you say yourself where the period goes. Write
`WHERE {{period order_date}}` in the step that has the date:

```sql
WITH picked AS (
  SELECT customer, amount FROM gold.orders WHERE {{period order_date}}
)
SELECT customer, SUM(amount) AS amount FROM picked GROUP BY 1
```

`{{period}}` alone uses the column under **Dashboard period**. The mark can stand
in more than one step. With "All time" it lets every row through. A query
without the mark is narrowed on its last SELECT, or on its result when that is
where the date is. When neither has the date, the widget shows all its rows, the
editor says so under the preview, and the card says "Not by period".

### A figure from metrics/

**A metric** in the visual builder lists the figures in `metrics/`. Choose one, how
it is split and per which step of time. The widget keeps the name of the metric and
not its SQL, so it changes when the metric is changed.

### The last line of a table

**Show summary row (totals)** adds a line under a table. A column of numbers is
added up. A share, a margin or an average is worked out again for all the rows,
with the formula in the query: a margin of `SUM(profit) / SUM(revenue)` is that of
all customers together and not the sum of their margins. Codes, years and shares
whose formula is not in the query are left empty. For each column you can choose
a sum, an average, nothing, or "Worked out again" with a formula of your own over
the columns of the table, such as `sum(variance) / sum(budget)`. The line is of
all the rows, also when the table shows only the first of them. It is the same in
both views, on paper, on links and in reports.

The total of a variance, or of another column that says it is the difference of two
others, is all of the one less all of the other. Sales without a product group have
no budget, so their own variance is empty, but they are sales and count in the total.
A month that has only one of the two, such as a budget for December before there are
any sales, is left out. A line under the table names the rows with only one of the
numbers and says whether they count. A result, sales less cost, is of the rows that
have both, since sales with an unknown cost are not all profit. Where havn cannot tell
which two columns belong together, the total is left empty. A saved answer shows the
same total on its page, on the front page, on a dashboard, in a report, behind a link
and in Excel.

**A total for each** adds a line under every customer, product group or month in a
table that has several rows for each. The rows of one stand together, and each line
is worked out from all its rows by the same rule as the last line. In the simple
view it is "Totals in the table" under "Customize".

Drag over cells, or press one and then another with Shift held, and a box at the
bottom says how many they are, their sum and their average. Percentages have no sum.

People whose account is locked to the simple view (`simple_only`) see a
dashboard built here only when it holds a saved answer, or when **Show to
people who only have the simple view** is on in the dashboard's settings.

## Share links

Open a dashboard, open the **⋯** menu at the right of its top bar and choose
**Share**. The same menu holds **Print or save as PDF**, **Refresh now**, how often the dashboard
refreshes by itself, **Fullscreen** and, while editing, **Filters** and
**Settings**.

| | Signed-in viewers | Public link |
|---|---|---|
| Who can open it | anyone with a havn account and read permission | anyone with the link |
| Runs as | the person viewing (their own masking) | a "view as" user or role you choose |
| Who can create it | editors and admins | admins only |
| URL | `/p/<link id>` | `/p/<secret token>` |
| Expiry | optional | optional (default 30 days in the dialog) |

Every link can be revoked at once from the same dialog; the record stays for
the audit trail. Creating, changing and revoking links are written to the
audit log as `dashboard_publish` and `dashboard_unpublish`.

### Public links

* The token is 256 bits of randomness. Only its SHA-256 is stored, so the
  link is shown **once**, when it is created. If it is lost, revoke it and
  make a new one.
* **View as** decides governance for everyone who has the link:
    * a **role** (`viewer`, `editor`, `admin`). Admins are exempt from
      masking by default, so `admin` shows raw values.
    * a **user**. The user's current role is read on every request: demote
      the user and the link shows less straight away; delete the user and the
      link stops working.
* Public viewers get no error detail (a failing widget says "could not be
  loaded"), and the freshness line shows when the data was built, not which
  models it came from.
* Requests are rate-limited per link and client address.
* A browser signed in as a `simple_only` user (see [Simple View](simple-view.md)) opens a
  public link like anyone else. A link for signed-in viewers answers 403.
* Turn public links off for a project with `sharing.public_links: false`
  (existing links stop working too), and cap their lifetime with
  `sharing.max_public_link_days`.

### What a viewer can do

* Use the dashboard's filters and parameters. Values are checked against the
  filter's type (a date range must be dates, a number range numbers) and are
  bound as query parameters; only columns declared as dashboard filters are
  accepted. Dropdown options come from the filter's saved options query, run
  on the server.
* Switch pages, expand a widget, refresh. The page reloads its data every five
  minutes while it is visible.
* Not edit, not drill down or cross-filter by clicking charts (those build
  new filters on the fly, so they stay in the editor), not see SQL.

The page shows **Data as of**: the oldest last-build time
(`_havn.model_state`) among the models the widgets read, because a dashboard
is as fresh as its stalest input.

On a phone the widgets stack in reading order, with KPI tiles two to a row.

### See it as somebody else first

An administrator opens **View as...** in the menu of a dashboard and chooses a
person, or anybody with a role. The page opens in a new tab with the rows and
the values that person gets, as the simple view shows it. A line at the top says
whom you look as, and **End** makes you yourself again. **Settings, Governance,
Preview as user** opens the whole simple view the same way.

Nothing can be started or changed on the way, and only the pages of the simple
view that are read are open. What the person saw last, and the work they have
begun, are not touched and not shown. The audit log keeps who looked as whom.

A program can do the same with an administrator's token and the header
`X-Havn-View-As: user:kari` or `role:viewer` on a GET request under
`/api/simple/`.

## Embedding

Each link in the Share dialog has an **Embed** snippet:

```html
<iframe src="https://havn.example.com/p/<key>?embed=1" title="Sales" width="100%"
        height="600" style="border:0" loading="lazy" referrerpolicy="no-referrer"></iframe>
```

`?embed=1` trims the header and footer. `&theme=havn-light` (any color theme
id) matches a light host page.

Browsers only allow the frame when the host site is listed in `project.yml`:

```yaml
sharing:
  embed:
    allowed_origins:
      - https://intranet.example.com
```

Published pages (`/p/...`) are sent with
`Content-Security-Policy: frame-ancestors 'self' <allowed origins>`,
`Referrer-Policy: no-referrer` (the URL is a credential for public links) and
`X-Robots-Tag: noindex`. Every other page keeps `X-Frame-Options: DENY`.
Origins that are not a plain `scheme://host[:port]` are ignored.

A signed-in link inside an iframe asks for a sign-in in the frame, because
browsers keep a third-party frame's storage separate from the havn tab.

## Scheduled reports

**Data > Subscriptions** (or **Share > Schedule a report** on a dashboard) delivers a
whole dashboard, or one widget, on a cron schedule:

* **Recipients**: email addresses and Slack incoming webhooks.
* **Attachments**: a PDF, a PNG snapshot of the dashboard and a CSV of each
  widget's rows. Every report also has an inline summary with the KPI values
  and the first rows of each table.
* **Filters**: fixed values for the dashboard's declared filters. One you do not
  change is as the dashboard opens.
* **Only send when**: a condition on one widget, for alert-style reports:
  its headline value is above, at least, below, at most, equal to or other
  than a number, or it returns rows / no rows. A report whose condition does
  not hold is recorded as skipped. **Send now** offers **Send anyway**.

A report runs as its **owner**, the person who created it, with the owner's
current role and masking, whoever presses Send. Only the owner or an admin
can edit, send, preview or delete it. If the owner is deleted the report fails
until it is recreated.

Every delivery is recorded (click the status on the Subscriptions page to see the history)
and audited as `report_delivery`, with each channel's result.

A report's name is 1 to 100 letters and digits of any language, spaces, `.`,
`_` and `-`, and starts with a letter or a digit. It becomes the subject of the
mail and the name of the files unless you give a subject.

### Schedules

Schedules are standard five-field cron (`0 7 * * 1-5` is weekdays at 07:00),
evaluated in `scheduler.timezone` from `project.yml`, or in the server's local
time when that is not set. The scheduler that runs streams and jobs also sends
reports; start it with `havn serve --schedule` (or `havn schedule start`).

The project's `scheduler:` settings apply to reports as they do to streams and
jobs (see [Scheduler](scheduler.md)). A report that comes due while another
run holds the scheduler is sent when that run is done. One whose time passed
while no scheduler was running is recorded as `missed`; with
`scheduler.catchup: true` the newest missed one is sent at the next start.
`havn schedule --history` lists every fire. A report is sent at most once per
scheduled minute, also across restarts.

### Configuration

```yaml
reports:
  base_url: https://havn.example.com   # links in reports point here
  smtp:
    host: smtp.example.com
    port: 587
    username: ${SMTP_USER}              # from .env
    password: ${SMTP_PASSWORD}
    from: havn reports <reports@example.com>
    starttls: true                      # or ssl: true for port 465
  slack_webhook_url: ${SLACK_REPORTS_WEBHOOK}   # the "default" Slack target
  allowed_recipient_domains: [example.com]      # empty: any address
  max_rows_per_widget: 1000
  charts: auto                          # "off" to never draw charts
```

An administrator can fill in the mail server in **Settings > Alerts** instead, and send a test from there. The
password is then kept in `.env`. Alerts by e-mail go through the same server.

Slack targets on a report are `default` (the URL above, or
`alerts.slack_webhook_url`), a `${VAR}` from `.env`, or a webhook URL. Stored
URLs are shown shortened in the UI and API because a webhook URL is a secret.

A link to the dashboard is included when `base_url` is set and the dashboard
has a signed-in link.

### Rendering, with and without charts

Reports are rendered on the server without a browser.

* With matplotlib (`pip install "havn[reports]"`), chart widgets are drawn
  as images: inline in the email, as the PNG snapshot and in the PDF.
* Without it, the email has tables and KPI values, the PDF is text-only
  (KPIs and tables) and the PNG is left out with a note in the email. The
  Subscriptions page says which mode the server is in.

Every chart type is drawn as the dashboard draws it, with the settings, colors
and number formats of the widget. A chart that the rows hold too little for, such
as a radar of one row, appears as a table.

A picture chosen from a file is in the email and, with matplotlib, in the PDF.
SVG files are left out, and a picture given by its address is only in the email.

A report follows the language of the simple view (`simple_view.locale`) where
that is turned on, and is in English otherwise.

## CLI

```bash
havn reports list                         # name, dashboard, schedule, owner, last result
havn reports send "Daily sales"           # deliver now, as the owner
havn reports send "Low stock" --force     # even if the condition does not hold
havn reports preview "Daily sales"                      # writes Daily_sales.html
havn reports preview "Daily sales" -f pdf -o out.pdf    # or png
```

When `havn serve` is running for the project, the commands go through its
API (set `HAVN_TOKEN` if auth is on); otherwise they open the warehouse.

## API

| Method | Path | Permission |
|---|---|---|
| GET/POST | `/api/dashboards/{id}/shares` | write (public links: admin) |
| GET | `/api/shares` | write |
| PATCH/DELETE | `/api/shares/{share_id}` | write (public links: admin) |
| GET | `/api/published/{key}` | none for public links, read for signed-in |
| POST | `/api/published/{key}/query` | same |
| POST | `/api/published/{key}/filters/{filter_id}/options` | same |
| GET/POST | `/api/reports` | write |
| GET/PUT/DELETE | `/api/reports/{id}` | write; changes need owner or admin |
| POST | `/api/reports/{id}/send?force=` | owner or admin |
| POST | `/api/reports/{id}/preview` | owner or admin |
| GET | `/api/reports/{id}/render?format=pdf\|png\|html` | owner or admin |
| GET | `/api/reports/capabilities` | write |

Storage: `_havn.dashboard_shares`, `_havn.reports` and
`_havn.report_deliveries`, created on first use.
