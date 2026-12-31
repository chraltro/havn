# Dashboards and scheduled reports

How a dashboard is put together in the engineer view, and how it is sent to
somebody's inbox or Slack channel on a schedule.

## Charts

The dashboard editor, the query page, **Ask** and the simple view draw charts with one library, `frontend/src/charts`. A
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

The widget editor is in English, or in Norwegian for somebody who has chosen
that.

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
for every other row. The simple view and paper draw the same.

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

### Colours that follow the number

A bar, a slice, a circle or an area can have its colour from its number, for
example green for the lowest and red for the highest. It works on every chart
where each mark has one number: bars, columns, pies, treemaps, funnels, heat
maps and maps. "Palette" in the widget editor has the choice, and "Customize"
on a tile in the simple view. You can also ask for it: "traffic light colours,
red for high".

Without limits, the middle colour is the middle number, so one very large
number does not make the others look alike. Where there are numbers on both
sides of zero, the middle colour is zero. With limits, each colour begins where
you say. The setting is `valueColors`:

```json
{"colors": ["#2b9348", "#f0b400", "#d62839"], "limits": [1000000, 5000000]}
```

A name that has a colour of its own keeps it.

### Charts on a map

The type "Map" takes one column that says where, and one number for each place. The
column can hold continents, groups of countries such as the Nordics, the EU, the
Middle East or EMEA, countries (names in English or Norwegian, or ISO codes), counties,
states and provinces, Norwegian municipalities (names or numbers), Norwegian
postcodes, or towns with more than 5,000 inhabitants anywhere in the world. In
Norway smaller towns are known too. Columns named `lat` and `lon`, or `latitude`
and `longitude`, place the rows directly, and the names can then be anything.

Areas are shaded: a darker colour is a larger number. Towns, postcodes and points are
circles, where a larger circle is a larger number, unless they are added together to
areas with "Drawn as".

havn finds out from the values and the name of the column what they are. A column
called `kommunenummer` or `postcode` says what a number such as 0301 means. With a
column of countries beside the towns, Paris can be in Texas. What it cannot place is
listed under the map with its number.

The section "Map" in the widget editor has these settings:

| Setting | Key | What it does |
|---|---|---|
| Shows | `mapView` | `world`, or the name of a place: `Europe`, `Nordics`, `Norway`, `Oslo`. Without it, the map shows the places in the data |
| Drawn as | `mapBy` | `circles`, `municipality`, `region`, `country` or `continent`. Places in the same area are added together. An average or a share cannot be, so those are shown as one circle per place |
| The names are | `mapLevel` | `continent` (groups of countries too), `country`, `region`, `municipality`, `town` or `postcode`, where havn guesses wrong |
| Country they are in | `mapCountry` | A country for all of the names |
| Names on the map | `mapNames` | `false` leaves them out |
| Transparent circles | `seeThrough` | From 0, solid, to 100, only the edge. Also for the dots of a scatter and a bubble chart |

The maps are part of the package. Nothing is fetched from a map service, and no
service is told which places you look at. The shapes and names are from [Natural
Earth](https://www.naturalearthdata.com) (public domain),
[Kartverket](https://www.kartverket.no) and [GeoNames](https://www.geonames.org)
(both [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), made smaller for
havn. Each map names the ones it uses, in its corner.

## Filters

**Filters** in the **⋯** menu holds the filters of the dashboard. Each stands in the
strip over the page or **on the page**, where it is moved and sized like a chart. It
can be shown as a list that opens, as a button for each value, as an open list, or as
a slider for dates and numbers. It has the colours of the dashboard, and the simple
view and published pages show the same one.

**Starts with** is what the dashboard opens with: a value, or for dates a period that
moves with the days, such as "This year". Whoever looks can change it or choose everything.
Reports and printed pages say what is chosen.

**Which figures follow** lists the charts. Untick those the filter is to leave alone.
They say so under the title when something is chosen.

Rows without a value are one of the choices, and it is called "empty". Pressing "empty"
in a chart keeps the same rows.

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
It is the same in both views. See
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
both views, on paper and in reports.

The total of a variance, or of another column that says it is the difference of two
others, is all of the one less all of the other. Sales without a product group have
no budget, so their own variance is empty, but they are sales and count in the total.
A month that has only one of the two, such as a budget for December before there are
any sales, is left out. A line under the table names the rows with only one of the
numbers and says whether they count. A result, sales less cost, is of the rows that
have both, since sales with an unknown cost are not all profit. Where havn cannot tell
which two columns belong together, the total is left empty. A saved answer shows the
same total on its page, on the front page, on a dashboard, in a report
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
  base_url: http://127.0.0.1:3000     # the link in a mail points here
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
API; otherwise they open the warehouse.

## API

| Method | Path | Permission |
|---|---|---|
| GET/POST | `/api/reports` | write |
| GET/PUT/DELETE | `/api/reports/{id}` | write; changes need owner or admin |
| POST | `/api/reports/{id}/send?force=` | owner or admin |
| POST | `/api/reports/{id}/preview` | owner or admin |
| GET | `/api/reports/{id}/render?format=pdf\|png\|html` | owner or admin |
| GET | `/api/reports/capabilities` | write |

Storage: `_havn.reports` and `_havn.report_deliveries`, created on first use.
