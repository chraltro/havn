# Changelog

All notable changes to havn are documented in this file.

## [Unreleased]

### Added
- A company in Tripletex's test environment can be connected in the simple view: "I have a test account" under the API
  token asks for the consumer token and the employee token.
- PostgreSQL: the list of tables says how many rows each has, and what somebody has written about it in the database.
- The financial year can begin in another month than January. It is chosen under "Our rules", and "this
  financial year" can then be asked about, and chosen as the period of a dashboard.
- While a question is being worked out, the page says what is written right now: "Writing silver.customer", "Writing the
  check “Invoiced excluding VAT”". It needs Claude Code as the provider; the others answer all at once.

- "See why" on each thing to go through. It opens with the reason, what the posting is odd beside, and the line in the
  voucher that it is about: the other months of the account as bars, the supplier's other bills, or the customer's
  invoices and payments with what was owed after each. Two vouchers that look the same are set side by side.
- "What havn did" under Observe, for administrators: for each question, change and conversation with the agent, what was
  asked, what the language model thought in its own summary (with Claude Code), what it answered, what was decided and
  why, which files were written and what failed. It is kept for 30 days in `.havn/why`, out of git. The server's own log
  gets a line of each without the texts; the texts too once an administrator turns that on.
- Models written for an answer say what each column is: every column of a gold model, and in silver those that are
  calculated, renamed or easy to misread. A column that is only passed on keeps the text it had.

### Changed
- A change to a saved answer changes the model that was there. It used to be written beside it as `revenue_2` and stay
  that way. Something else that reads the model keeps it as it is, and "What havn did" says so. "Save the change" is the
  first button; the old answer can be kept too. An answer that already has a `_2` gets its plain name back at the next
  change, when that is free.
- Simple view on a phone: the menu is one list with what is seldom used behind "More in havn", the page under a menu or a
  sheet stands still, what is pressed shows it at once, and a page that is opened no longer goes empty first.
- Simple view: a dashboard has one field to ask in. The one for what to change or add on it is under "Change".
- Simple view: a new look for the dashboards. They stand side by side, full width, and are swiped between on a phone;
  the question and the menu are always at hand. A number over time has its numbers on the bars, and a press on a field
  lets it grow to the whole window, where each bar can be picked and the rows behind it opened. "Previous look" in the
  menu brings the old one back, and the new one again.
- Simple view: a dashboard that has been worked out is shown at once the next time it is opened. Each visit to the front
  page used to throw away what was kept.
- Both views are calmer. Each page shows its main thing, and the rest is one press behind it.
- Simple view: what a page is for stands beside its name, such as "New dashboard" and "Connect a data source", and the bar
  at the bottom is there only when there is something to decide. The settings are one list, with the large ones folded.
- Simple view: a dashboard has "Change", "Show somebody" and "More" on one line with the period. "Show on a big
  screen" and "Update the numbers" are under "More".
- Simple view: answers that are not saved are folded under the saved ones, and a line is pressed anywhere.
- Engineer view: the tabs stand in the top bar. Ask, Docs, Subscriptions, Live, Unit Tests, Schema drift and Diff are
  under "More", each with what it is for, and the search finds every page by its name.
- Engineer view: files and tables are beside the editor, and one press away on the other pages. The output opens when
  something runs.
- Engineer view: "Quality" opens with one line that says how the checks went. "Data Sources" opens with the connectors
  that are there, and "Add data" has the ways to bring in more.
- An amount that is worked out from several tables, such as order lines in euro with a cost price that changes, is
  checked line by line against the source. Such questions used to end without an answer.
- A ledger that only has the invoice number in its text, as "Invoice 50001", is matched with the list of invoices.
- A check that two sources find each other counts only the rows the number is made of: a bank posting without a
  department says nothing about sales per department.
- A number on a dashboard called "Sales per month against last year" is of the dashboard's own period. It used to be of
  last year.
- What customers owe according to the ledger says which day it is of, and not the dates of every posting behind it.
- Some kroner of several million are said to be rounding when no single month holds them.
- The name of a product, a department or another thing is no longer hidden as if it were a person's.
- An answer somebody has gone on from stays among what they have asked before, when the next one is about something else.
  It used to go when a new question was asked under it.
- A dashboard with "month by month in 2026" shows every month of 2026. It used to be one bar, for December.
- When a check differs in one period only, it says which and both numbers of it, and not the total of every year.
- The table behind an answer about one period opens with the names of that period. All periods are one choice away.
- What is invoiced is held against the ledger more often, also when the number is made for a dashboard.
- "Compare two lists" opens with two lists only when they have amounts in common, and else asks for the other one.
- Whoever may change a dashboard can make the period they have chosen the one everybody sees, with one press.
- Someone who can only read answers finds the newest ones on an empty front page.
- A question that is not sent yet is still there after a look at another page.
- A question is sent back to the language model less often before it is answered: a check of a part now counts for every
  number the part is in, and a year named in the question is the period shown.
- A code typed wrong in the source, such as a letter O for a 0 in a job number, is not put right on a guess. Its rows are
  kept apart and counted under the checks.
- What was earned on a customer or a job is shown also when fewer than five people have worked on it. Pay, absence, and
  hours split by who did them are still held back in small groups.
- A cost such as hours times what an hour costs is checked against the source, also when the rate is in another table.
- Sales per month and sales by customer are shown also when the ledger has a sale with no invoice behind it. The check
  says how much, in which month and what it means. They used to be refused.
- Every join that leaves rows out is counted under the checks, whether or not the one who wrote the plan said so.
- A dashboard opens in less than half the time after the numbers have been updated, where its answers are about what
  customers owe or other numbers that stand at a day.
- "Bank balance per month" says how long the money lasts in a sentence, and leads to the cash flow for the coming weeks.
  It used to be a chart with a hole in every month the balance had risen. It also says how much of the balance is tax
  withheld from wages. Answers that are saved already have it too.

### Fixed
- On an iPhone whose browser shows pages smaller than usual, the page no longer stays too wide for the screen after
  going back, or after closing what came up over it. It holds for every page, shared links included.
- On an iPhone the bar at the bottom no longer hangs in the middle of the page after going back.
- Simple view: the menu that comes up when a field is held no longer closes by itself when the page is at its top.
- Someone with only the simple view got an error, in English, when they opened "To be reviewed".
- What is overdue is measured on the same day in an answer in words as in any other, and says which. Customers are called
  by their name there, also when names are hidden from the language model.
- While a later question is worked out, that question stands on the page, and not the first one.
- The text about a number names the year. It could call 2026 "this year" in January 2027.
- An amount that belongs to no customer is called "no customer", and is not counted as one of the customers.
- A server error is no longer said to be a missing network.
- The list of answers says that its times are of the numbers. The list of people is in order on a phone.
- The panel behind a number that is something less something else shows what it is made of also when the amounts lie in
  one column: invoices, less materials, less hours.
- A tile on a dashboard is not called "Earned per customer 2" when the first one is not there.
- Sales could land on the customer on the invoice and the costs on the customer on the job, where one customer is
  registered twice: the total was right and both lines were wrong. They now go to the same one, and havn looks for two
  names that look alike where one lacks a part of the calculation. If it still is so, the answer says it.
- A hidden column that a model only passes on, and nobody reads, no longer stops a question to be looked at first.
- "Left after hours and materials" has its currency, and so has a cost of hours. "16 hours" is no longer followed by
  "(h)". What a number is made of has names in the reader's language, and "Reads from" stands once.
- Names in an answer that look alike are pointed out before it is saved too.
- "Choose tables" opens at once and says that it is asking the source.
- On the first day of a month, the invoiced sales of the month before were called yesterday's sales in the web shop.
- A further number that is missing in many of the periods is no longer drawn as loose ends of a line under the chart. A
  line under the chart says which number it is, and the table still has it.
- Two who opened the front page at the same moment could get an error instead of what has moved in the numbers.
- Somebody who leaves a page while it loads no longer fills the log with errors, and what was read of that page is never
  kept for the next one.
- A list with several numbers after each name has a heading over each of them. They used to stand together in grey.
- The lines of an income statement have no sorting number on the front page, and have English names on an English page.
- An average in days has one decimal, and the numbers in a list have the same number of decimals.
- Paying early is no longer shown in red.
- A meeting report says how many rows come with "Show all", also where an earlier period has customers this one does not.
- Escape closes what was opened to change a tile. Thousands and millions are offered only where there are amounts.
- On a phone, the engineer view shows which column each masking rule is for, and everything about a job. The buttons
  used to cover it.
- The engineer view said in English, also on a Norwegian page, why a project cannot be deployed and how many models a run
  had. A column nobody may see elsewhere was said to be seen by "nobody".

## [0.9.6] - 2027-01-01

### Added
- When a figure in a meeting report has moved, the report lists the vouchers that moved it, each with its amount in the report, its amount now and the difference. A press opens the voucher. This works for figures that are a sum of vouchers, invoices or orders, and for reports prepared from this version on.
- The list of odd postings in Tripletex looks for more: customers invoiced twice, the same voucher twice, the same cost
  from a bill and from the bank, bills paid with too much or too little, payments on the wrong customer, VAT, account or
  amount unlike the supplier's other bills, a date in the wrong year, small things booked as assets and large ones as
  costs, money set aside and forgotten, and one supplier's bill or one customer's invoice that is missing.
- **Compare two lists** shows why a bank statement and the bank account in the books differ in a month, or any two
  lists with days and amounts: what is missing from each of them and what is in another month, down to the øre.
  Payments that were joined or split are put together, and so are payouts that a fee was taken off. A press on a line
  from the books opens the voucher.
- **Cash flow for the coming weeks** shows what the bank is likely to hold at the end of each of the next thirteen weeks,
  the week there is least, and what each week is made of. It is counted from the books: open invoices by how late each
  customer usually pays, unpaid bills, VAT and payroll tax on the day they are due, and what is usual for the rest. You can
  add what the books do not know of. The page says how far off the same count has been in your own books.

### Changed
- A meeting report cannot be prepared while the last load of a source behind it has failed. The draft says which source, when it failed and which day the figures are from.
- Bills entered twice are found by supplier and invoice number, also when the text differs. A shop's daily takings, what is
  done with the year's result, and costs that vary a lot are no longer listed as odd.

### Fixed
- A visit opens the view the project is set to. Going to the engineer view once made it open there ever after in that browser. Now that lasts as long as the tab.
- A model with `CURRENT_DATE` or `CURRENT_TIMESTAMP` in it can be opened when something in the project is hidden. havn took the word for a column it could not follow, and closed the whole table to everybody. Tables that are built already open without being built again.

## [0.9.5.1] - 2027-01-01

### Fixed
- The list of odd postings opens for everybody who may see the books. With the columns havn suggests keeping from Claude, which include the text on the vouchers, the front page said how many were waiting and the list answered that there was no access. Only administrators of a server with logins could open it.
- Claude can look through the odd postings when the voucher text is hidden from it. It gets the rows with stand-ins for what is hidden, and used to get none.

## [0.9.5] - 2027-01-01

### Changed
- "Tidy up" has a page of its own under Build in the engineer view, and a button on the Tables page. It was the last of eight tabs under Quality.
- The models to choose between, in the agent panel and for the simple view's answers, are those Claude Code on the server says it has. A new model is there when Claude Code has it, and not when havn has a new version.
- The sample company is loaded a second faster.

### Fixed
- "Tidy up" finds models that are about the same thing also when they do not say what their key is. Models made before 0.9.3 do not, and the page said that there was nothing to merge. It now says how many models it compared, and names those it could not.
- Sales in one city are no longer shown as another number for the sales of all of them. An answer that says in its name which rows it is of is held only against answers of the same rows, and where two numbers do differ the page says which of them leaves something out.
- The number of rows is in the same column for all the tables on the Tables page.
- The number of rows on the Tables page comes in half the time. The page asked for it three times.
- On an iPhone and an iPad the page gives a little when it is pulled past its top or its bottom, and springs back.
- After a merge, an undo or a removal under "Tidy up models", the list of tables and the number of models on the page follow at once.

## [0.9.4] - 2027-01-01

### Added
- Each load from Tripletex is held against the trial balance in Tripletex, account by account and month by month. Until now a check could only see the postings that had come. A month that differs is fetched again, so a correction far back is found in the same load and not within a week. What is still different is shown with both amounts on the sources page, on the front page, on answers made of the ledger, and under "Needs attention" in the engineer view.
- A voucher number or an invoice number among the rows behind a figure opens the whole voucher, with both sides of it. From Tripletex there is also a link that opens the voucher there, with your own login.
- "How the number came to be" also says how the figure is calculated, when the data was loaded and whether it agrees with the trial balance. It can be printed or saved as a PDF, and has an address of its own, so that a link to one figure can be sent to somebody.
- "Income statement" is a ready question. It has the result line by line from the general ledger with the year before beside it, and subtotals on the page, on dashboards, in reports and as formulas in Excel. It is held against the ledger, for both years. Accounts outside the Norwegian standard chart of accounts are asked about before a total is shown, and one that comes into use later is counted on a line of its own until somebody places it.
- What looks odd in the books is gathered in cases. The same bill entered three times is one case, and so is a cost that is missing one month and high the next. Each says how much money may be wrong, and gets one answer. A bill that has been reversed is no longer listed.
- What "needs fixing" is followed up. It has a tab of its own, and "Load now and check" fetches from the source and says what is put right, what is still there and what has changed. What still stands after a week waits for somebody again.

### Fixed
- A notebook step that was stopped at its time limit was counted as running until havn was restarted, and havn did not close the warehouse when it was shut down.
- The list of tables in the engineer view no longer changes shape when the row counts arrive. The vouchers, debit and credit of a ledger are shown on the sources page, where they are checked, and no longer there.
- In January, choosing "This year" or "This quarter" in a date filter marked "This month" instead. The figures were right.

## [0.9.3] - 2026-12-31

### Added
- An answer in words can be asked a follow-up, such as "why is that?" or "show the first one as a chart". The new answer knows what was asked and told before it, and stands under it on the same page. If it cannot be answered, what stands is still there.
- What an answer with a chart cannot say by itself can be looked for in the data, with that answer in mind.
- An answer in words can be saved. It then stands among your answers, and only you see it.
- Hold a graph, on the front page or on a dashboard, to move it, change it or take it off. It follows the finger, and the others make room while it is moved. What was done can be undone.
- The front page has an "Edit front page" button. Every answer and graph then has a grip and a cross, and each person arranges their own page.
- Numbers can be shown on a map, in answers, dashboards and reports. Areas are shaded by their number: continents and groups such as the Nordics, the EU and EMEA, countries, counties and states, and Norwegian municipalities. Circles show Norwegian postcodes, towns all over the world, and rows with a latitude and a longitude, and they can be added together to any of the areas. Ask for a map, or choose "Map" where you choose the chart. The maps are part of havn, so nothing is sent to a map service.
- Colours can follow the number, such as green for low and red for high, on bars, columns, pies, treemaps, funnels, heat maps and maps, and in reports. Ask for it or choose it in the settings of the chart, with limits of your own if you want them. A question that asked for it got one colour for everything.
- The circles on a map, and the dots of a scatter or bubble chart, can be made more or less transparent.
- What havn should remember: notes Claude follows in both views. Some are for everyone, such as "leave internal customers out of revenue", and some only for you, such as "short answers". You write, change, pause and delete them yourself under Settings. When you correct an answer, the page asks whether to remember it, and an answer says which notes it followed.
- Claude reads the descriptions of tables and columns wherever it chooses between them, those of loaded tables in `sources.yml` included. It had them only for some questions.
- The agent in the engineer view and `havn ask` follow the company's own rules. Only the simple view did.
- "Tidy up models" under Quality in the engineer view finds models that hold rows about the same thing, and models nobody reads. Claude writes a merge, and havn builds everything both ways and compares every row before you see it. Where only one model leaves some rows out, you choose whether all of them should, and see which numbers that changes. A merge can be undone, answers and dashboards included, until you close it.
- Under Settings, in both views, you choose the language model that works out answers and how much it thinks.

### Changed
- Answers in the simple view share their silver models. A new question reads the one that already holds the thing it is about, and what only that question leaves out stands in its gold model. Each question used to make silver models of its own.
- An answer is shown as soon as its number is ready. What Claude writes about it comes a few seconds later, on the same page.
- A question that compares this year with the year before is not planned twice. That took 20 to 50 seconds.
- Settings in the engineer view is a list of titles, and a press opens one. Language has a title of its own.
- What has been done while an answer is worked out stays on the list, with its mark.
- "Show what will change" is called "Preview".

### Fixed
- The Git page listed havn's own notes about answers as changes to commit, when the registry was in the project. They now stay out of Git wherever the registry is. The page shows each file by its name, with its folder under it.
- On an iPhone in a browser that shows pages smaller than usual, the page could be wider than the screen after a field had been written in, and stay so through a refresh. It is now put back.
- A chart with columns or a line said what its numbers are twice, above the chart and at its axis.
- On a phone a chart had one label when a finger rested on it and another when it was tapped. There is now one, and it follows a finger that slides over the chart.
- Safari shows havn's icon in its tab and on the home screen of a phone. It found none.
- The field you write in stays in view when the keyboard of a phone comes up. It could stand behind the bar at the bottom.
- The row of tabs in the engineer view could be pulled up and down on a phone.
- The top line of the simple view could stand behind the clock on an iPhone, after going from a long page to a short one or after the keyboard had closed.
- The top line could also go out of reach on an iPhone after the page was pulled down to load it again. It was the browser's own spinner that moved the page, so on an iPhone and an iPad havn now has its own pull to load again, which lies on top of the page.
- A finished answer in words was listed on the front page as something you were working on.
- The front page says that new data is being loaded while it is, also when you started it yourself. It said that the data was not loaded.
- The row for unfinished work on the front page has its buttons beside each other on a phone.
- The settings of a tile with many names have the colours of the eight largest first. A press shows the rest.
- A long number was cut off among the answers you can add to a dashboard.
- When a change is not the difference between the two numbers beside it, because one of them covers a longer time, the page says so.
- A question about a customer by name, where names are hidden from Claude, is answered as a table or a chart. It was answered with sentences about other customers.
- When a calculation finds nothing that fits the question, the page says that there may be none. It said that the numbers could not be confirmed.
- "Do more customers buy boots than jackets?", "who is our best customer?" and "tell me in a few words" are answered in words. They often gave a chart, or a question about what a word meant. The usual meaning is taken, and the answer says which.

## [0.9.2] - 2026-12-31

### Added
- The simple view offers every kind of chart that fits the numbers, for an answer and for a tile: area, stacked area, heat map, columns, waterfall, treemap, funnel and donut besides the ones it had. A question can ask for them by name.
- A question can be answered in words: the key findings, why a number moved, a yes or a no, a summing up. Each sentence is checked against the rows it was written from, and those rows are one press away.
- Rows that need a person can be gone through and judged, in both views: it is fine and why, or it needs fixing. A row that was judged does not come back unless its amount changes. A reason can hold for every row like it, also those that come later, and is then kept in `rules.yml`. The odd postings from Tripletex work this way, and any model can with `@assert judged(key, column)`.
- Claude can look into those rows first, when you ask it to or after every scheduled load. It looks in the data and says which rows look fine and why, and what to check in the others. Each text is checked against the rows it was written from. A row waits until a person has judged it, and all that look fine can be accepted at once.
- The rows without a value can be chosen in a filter, and picked by pressing "empty" in a chart. They can be given a colour of their own.
- A setting in `project.yml` that havn does not know is told, with the line and the name that was probably meant: in the editor, when it is saved, by `havn validate` and in the log of `havn serve`. A misspelled setting was ignored without a word.
- A unit test of an incremental model or a snapshot can have more than one load. `then` lists the loads after the first, with the rows that have come since, and they are run with the model's own strategy, key and filter. A filter that skips a late row fails the test. `same_as_full_build` compares with the same model built once.
- A live model refreshes when an ingest script or a connector has loaded a table it reads. The script had to call `advance_source` itself, and no connector did.
- When a check has stopped a build, **Home** says that the table still has the rows from the last build that passed, or that there is no table yet.
- havn asks which currency the amounts are in, once, under the first answer with an amount that nothing says the currency of. It can be changed under **Our rules**, and stands after amounts in answers, dashboards and reports.
- `havn doctor` says what is wrong with a project and its warehouse and what to do about it, and changes nothing. When an upgrade waits, it tries it on a copy of the warehouse first and compares the number of rows in your tables. A command that cannot upgrade the warehouse says so in a sentence. It showed the program's own error trace.

### Changed
- A column of percentages in a spreadsheet is read in percent: "25 %" is 25, and the name of the column says percent. It was 0.25 under a name such as `mva_prosent`. A file that is connected already goes on as it was, also when a new one takes its place.
- A table is built again only when what it reads has changed. A load that brought the same rows, or a model above that came out the same, no longer rebuilds everything below. Rows added to a table outside havn are seen as well. `havn transform` and **Runs** say of each model why it was built or left as it was.
- "Show all" keeps the chart it stands under. It turned a pie or a chart with several names into a list of bars. With more than 40 names it is still a list.
- That a number is in another answer already is said under the answer, not as the first thing on the page.
- A figure made by hand is offered the numbers of saved answers only, by the name each number was given.

### Fixed
- "Which month had the most credit notes?" opens with that month and its number. It opened with the last month that was over.
- "Hours per week in December?" opens with the last week of December that is over, and "Sales per month in 2025?" with December. They opened with the first week and the first month.
- The sentence under an answer about one month or year no longer calls its highest day "the highest there are figures for" when other months were not looked at.
- A dashboard tile with "Sales per day in October" is of the whole of October. It was of the first of October.
- An answer that is a share, such as wages as a part of sales, has its sentence again when the share has moved a lot. It was left out without a word.
- An answer in words has its dates written out: "13. april 2010" where it said "2010-04-13" and was refused.
- Changing the language no longer makes a dashboard say that "4 lines have other numbers", with "Lønn" gone and "Wages" new.
- "Show it per quarter" of a year no longer asks whether the year should become its last quarter. The two are held against each other over the same time.
- A question to Claude and a meeting report are prepared faster. The rules for hidden columns are read once for each piece of work that only reads, where they were read again for every table and number.
- When a text could not be made, the log says in which line of havn it failed, and still not what it was about.
- A number that is counted is no longer shown as money because of its name: the number of credit notes was "3 kr".
- The sentences the language model writes under an answer and in a report have the unit the page has. The model was not told the project's currency, so a sentence could say "at 2,034,030", and a sentence with an amount and no currency is now sent back to be written again.
- A list that is shown as a table no longer has its first five rows in large type right above the same five rows.
- On a phone a table whose last column stays put covered half of the column before it, such as the due dates of a list of invoices. Names and dates take a second line where that is enough to have every column in sight.
- An answer says how many rows it leaves out because nothing is filled in where they are chosen from: "Invoices 2026: 63 of 240 rows have nothing under Paid, and are not counted." That was said only when the language model thought of it, and was lost when a new answer was built on an earlier one.
- The numbers of a chart have the same number of decimals, also in a pie, a funnel and a waterfall. Hours and other things that are no money have only the decimals they need: "47.5" and "62.0", where it said "47.50" and "62".
- An answer in words could say the same thing twice, once from each of two tries. And a sentence may now name the project or the month the numbers were chosen by. Such a sentence was written once more, which took longer.
- A question that reads a hidden column has a link to where who sees it is chosen. And where one person uses havn, the page about hidden columns says that they are stars in the engineer view. It said that administrators see them there.
- An answer over time leads with the last month that has the number it is about. Sales against a budget that ends in April opened with "There are no numbers for November 2026".
- The note under a table with a difference says once which months lack one of the two numbers. It said it again of the budget itself.
- An empty file is refused with the words that it is empty. The page said that it did not arrive and asked for it again.
- Before a dashboard is made or changed in words, how each new number is calculated stands under the name of that number. It was one block of text.
- Whole numbers in a spreadsheet column called "Project", "Department" or "Customer" are read as names. They were amounts that could be added up, written "1,002".
- A last line in a spreadsheet with nothing but "Sum" in it is left out. It became a row without values, where the sum was not worked out in the file.
- An amount in a currency nobody has named has no word after it, as if it was counted: "49 000 order amount". The name stands once over the list.
- Orders or names that a short table has are not listed over it as well.
- The currency stands with the name of a second number beside the bars.
- Another time picked over an answer that is not saved is there at once. It was sent to the language model, which took up to half a minute.
- Findings stand with the most important one first, also when one of them had to be written again, and the same number is not told twice.
- What Claude writes has no currency when nobody has said which one it is. It could write "kr" while the figure above had none.
- A chart of what has changed the most shows the change for each name. The amounts before and now stood beside it and made it impossible to see. They are in the table.
- The line under a list says "All 60 together" when it is of more names than the list shows, and no longer has the name of the number after the amount. "The 3 smallest" of numbers below zero are "the 3 lowest".
- A column with yes and no is written "Yes" and "No" in checklists, charts, filters and reports. The checklist of a figure made by hand showed empty lines, and unticking one gave an error.
- Keeping "empty" together with other names in a filter keeps the rows without a value. They were left out of the number.
- While an answer is being worked out, the list always shows which step is running. Between two steps it showed one as done and the rest as waiting.
- Bars per date or month stand by the calendar with the newest first, and are written as dates.
- A grade from 1 to 5 is written "1" and not "1.00" in the checklist of a figure made by hand, and a missing one is written "empty" in the table.
- The sum of the names a chart leaves out is only the amount. It had the name of the number after it, as if that was a unit.
- A waterfall and a treemap have a piece for the names that are not shown, so the pieces come to the total.
- A treemap, a funnel or a stacked area with numbers below zero is drawn as bars or columns, with a sentence that says why, on a dashboard and in a report.
- A name has the same colour in every chart of a dashboard.
- A dashboard with a number per month, drawn as one column, step or square for each name, did not open.
- A figure made by hand per name and per month shows both. It showed only the names.
- A missing name is "empty" everywhere. Some charts called it "Not given".
- Pressing "empty" in a column, pie, treemap or funnel shows the rows without a name. It gave an error, or no rows.
- Reports, shared pages and the engineer view say when a chart has only some of the names, such as "The 10 largest of 46.". In a report it stands under the picture. A missing name is "empty" in the tables of a report as well.
- The card of a stacked column offers the rows behind its month, and lists the largest of the others first.
- A check with `severity=warn` was counted twice, the second time as one that has not run.
- Pressing "Ja" or "Nei" in a chart filters a dashboard in Norwegian. Every tile failed.
- "Other" in a funnel or a waterfall can no longer be pressed as if it was a name.
- A chart split by a name says what its numbers are. With one name left, a report wrote that name along the axis.
- A pie with one name left after a filter keeps the colour of that name.
- A long list of bars stays inside its tile. A filter with many names scrolls, and no longer stretches the page.
- A filter on the page where several names can be chosen opens as a menu when that is what you picked. It was always an open list.
- A list and a range on the same column can be on one dashboard. Choosing in the list gave an error page.
- A choice under "Customize" shows at once. The list jumped back to the old one until it was saved.
- The two kinds of chart that were both called "Columns" have a name each.
- A tile says "in total" once.
- A heat map of an answer with a name and a month, or with two names, is drawn. It said that it needed two categories. A key says what the lightest and the darkest shade stand for when the numbers have no room.
- A histogram of an answer counts every name. It counted the 8 largest. It says what it counts and what its numbers are, and a grade from 1 to 5 is no longer taken for the numbers.
- A chart that had nothing to draw at first follows the size of its tile once it has. It could run out over the text below it.
- On a phone the preview of a widget is large enough to read, and the names over a chart are all there. The preview was a miniature, and the second line of names was cut.
- A chip, tab or card that is no longer chosen or pointed at gets its own border back. It kept a white one.
- A table of an answer says "empty" where a name is missing, also when the names are numbers. It had a dash.
- A scatter or bubble chart says how many rows had no number and are left out. A bubble without a name is called "empty".
- "Starts with" for a filter can be "empty". It was a line without text.
- The name of a tile is no longer cut to one letter to make room for its dates. Under a single number the dates stand below it.

## [0.9.1] - 2026-12-30

### Added
- The database connectors take a `key_column`. A row that changed in the source then replaces the one you have, a row that was saved late is found, and rows deleted in the source go when the whole table is fetched, every seventh day unless `compare_days` says otherwise.
- With Tripletex comes a model that lists what looks odd in the books after each load: the same bill twice, a month without a cost that always comes, a cost far above normal, and a payment entered as a sale. Home shows them as a warning.

### Changed
- havn needs Python 3.11 and DuckDB 2. A warehouse file made with DuckDB 1.5 is opened as it is.
- A model whose check fails keeps the rows of the last build that passed. Until now the rejected rows replaced them, and dashboards and exports read them. The editor says when a table is from an earlier build, and "Show rows" reads the rejected rows from the model's query. Microbatch models still commit window by window.

### Fixed
- An API with more pages than `max_pages_per_poll` is refused. The first pages were saved as if they were everything, and the rest never came.
- The next page of an API is found where `pagination_key` says, also in a `Link` header, inside another field or as a relative address. The key is only sent to the API's own host.
- A poll that is broken off saves nothing. It could save the rows and lose its place, and the next poll saved the same rows again.
- An assertion with a macro that adds up rows works inside a live refresh.
- A table alias that is used again in another CTE or subquery is checked, listed and renamed as the table it stands for there. `havn validate` could refuse a correct model.
- A column added to a model and used in another before either is built is no longer called missing.
- "Show rows" works for a check that a table should be empty.
- A sample saved while its run is open in the DAG shows up without closing the panel.

## [0.9.0] - 2026-12-30

havn is for the one person at the computer from this version. What several people need is no longer in it.

### Removed
- Accounts and sign-in, with `havn users`, `havn serve --auth` and `--host`. `havn serve` answers on the computer it runs on and nowhere else.
- What only means something where others are: links to dashboards, answers and reports, choosing which rows a person sees (`havn rls`), the log of who did what, and pull requests inside havn (`havn pr`). `havn ci` and the data diff on a pull request in GitHub are as before.
- The doors for Power BI, Tableau, Excel and Arrow Flight.
- The backup taken every night. `havn backup`, and the backups under Settings, are as before.

A warehouse with accounts is not opened by this version, because everybody would be its administrator. Stay on 0.8.13 if several people use it.

### Security
- The rule about groups of too few people covers the total, the rows behind it and the filter together. The rows behind a hidden number could be opened, and leaving one group out of a total showed what that group was.
- Columns about absence are suggested hidden from everybody.

### Added
- Every list Tripletex, Stripe, Shopify and HubSpot have in their APIs can be loaded, and every sheet of a Google spreadsheet. A list the key does not open is skipped and named in the log.
- The database connectors list the tables of every schema or dataset the login may read, not only the one of the connection.
- Columns can be left out when a source is connected, or with `leave_out` in `project.yml`. They are never written to the warehouse.
- When the same thing is changed in two places, the one who saves last sees both versions and chooses. This covers answers, dashboards, reports, metrics, rules and files, in both views. Until now the last save won, and nobody was told.
- Dashboards that are open follow what others save.
- How a customer pays: overdue now, days late on average, and the last payment. Tripletex invoices get the date they were paid from the ledger.
- Names that look alike, such as a customer entered twice, are pointed out under an answer, with a way to count them together.
- An answer with the same numbers as one that is saved says so before it is saved again.
- A source connected with `havn connect` or in the engineer view can have its tables chosen in the simple view, and gets the names, checks and questions of its kind.

### Changed
- The license. Production use is free for one person per installation. For more people, or to offer havn as a service, you need an agreement with the licensor. Until now use inside a company was free for any number of people, and so was setting it up at a client. Earlier versions keep the terms they were released with. Each version becomes Apache 2.0 four years after its release, where the license had one fixed date for all of them.
- An answer, a tile and a report say when newer data has been loaded than they are made of.
- Charts with several amounts say once what they are counted in.
- An answer or a tile where every number is hidden says who hid them.
- The engineer view writes a length of time, a size and a large count the same way on every page.

### Fixed
- The top line of the simple view stays in place on a phone and keeps clear of the clock. It slid up behind the clock and was gone. The engineer view keeps clear of it too.
- A long note under a number on a dashboard is folded to its first sentence, with the rest one press away. In a small tile it pushed the chart out of sight.
- Home in the engineer view fits the width of a phone.
- The front page says that the last run was stopped. It said success.
- Somebody who may not run Python can upload a file.
- "How did October go?" is answered with the result first, and income and costs after it.
- A figure put together by hand can be made from the tables of every source, also when the source was connected outside the simple view.
- Text somebody has written under an answer stays when the numbers change, with a note about it.
- `DELETE /api/dashboards/{id}/cache` empties the kept numbers of the dashboard. It removed only those that had run out.

## [0.8.13] - 2026-12-30

### Security
- A source connected in the simple view is closed to people who have limited access to other sources, until an administrator opens it for them. It was open to them, with a warning.
- People who have only the simple view no longer get tables about persons in Power BI, Tableau and Excel, where groups of few people cannot be left out. The page that connects those programs says how many tables are left out.

### Added
- The engineer view in Norwegian. It is in English until somebody picks Norwegian under Settings > Colors and fonts, and the choice is shared with the simple view.
- Several spreadsheets can be uploaded in one go.
- A reader with limited rows gets the sections of a finished report worked out from their own rows, where those sections were left out.

### Changed
- The simple view is in English until somebody picks Norwegian. A project that should start in Norwegian sets `simple_view.locale: nb`.
- The note on a dashboard about tables without a schedule is one line that opens and closes.
- What a report says about its earlier versions is shorter: "Version 2", "Changed since the version before".

### Fixed
- Bars in a printed report stand together, and long names are not cut.
- Names of jobs are not cut on a phone.

## [0.8.12] - 2026-12-30

### Security
- A row policy on a view was accepted without having any effect. It now holds, also in what other models read from the view.
- What Claude is given to answer a question, such as sample rows and lists of values, follows the row policies of the person who asks.
- An editor with limited rows no longer sees hidden totals in the preview of a link.
- Groups of too few people are counted over the rows the reader may see. A reader with limited rows could be shown a group of two.

### Added
- A page for each person under Settings where an administrator picks which rows of each source they see: all, none, or those with chosen values. What belongs to the rows, such as the jobs on a lift, follows along.
- Somebody who sees a part of the rows is told so beside the number, and an empty answer or export says that the reader lacks access.
- The last step of connecting a source names the people who have limited access elsewhere and see everything in this one.

### Changed
- The front page is each person's own. "Add to front page" on an answer or a dashboard concerns only whoever presses it.
- A single name shows the other number of its row as well, where the chart would have been.
- The names a report section opens with are not listed once more over a chart that has them.
- The list of sources has one menu per source, and the page of an export has two buttons and a menu.
- An answer with several numbers shows a line of SQL for each of them.
- The last row of a table says how many rows it is of, where it said "All 3".

### Fixed
- A report could refuse to be made ready with "the figures have changed" when two names had the same number. Names with the same number now always come in the same order.
- A draft report carries the name of whoever made it, also when somebody else reads it.
- A chosen month is written as that month, where it said "since November 1".
- An answer is no longer marked as changed for one person because another one sees fewer rows.
- Signing in works when the phone writes a capital letter in the user name.
- A page you may not open says so. It asked you to check your network.
- A sum that the source check cannot follow is not taken for a count of rows. The answer got a note that it had not been checked.
- A total has the same decimals as the numbers under it.
- A chart with several lines has its unit over it, like the others.
- A tile you have no access to no longer adds that it does not follow the period you chose.
- Names stand beside their numbers again in the bar charts of the engineer view on a phone.

## [0.8.11] - 2026-12-29

### Added
- "Show all" under a chart that has room for some of the names only. A pie opens as a list of bars.
- What else is known of a name, such as the address of a lift, stands under it in the chart.
- An answer can be put on the front page, from "More" on its own page.

### Changed
- Nothing gets on the front page by itself. It has the dashboard and the answers somebody has put there, and neither a list of saved answers nor a line that says an answer is ready.
- A number says what it counts: "27 stops" and "78,597 kr", in figures, on the label of a bar you press and in the rows behind it.
- The time is a part of the title, "Lifts with the most stops this year", and is changed there.
- The rows behind a number are introduced by how the number comes from them: how many they are, or the sum or the average of a named column.
- The way from the source to a number is drawn as boxes and arrows, with names a person can read.
- A method of one step is one sentence with its SQL.

### Fixed
- An average says that it is one, and what changed it is shown by the groups that did, without parts that add up to nothing.
- A step that only reads a table or shows the answer is left out of the method.
- The label of a pressed slice no longer covers the text and the button under the chart.
- "January to November" is written "from January to November".
- An answer that has not been built says nothing of when it was, where it said "never".

## [0.8.10] - 2026-12-29

### Added
- The line of SQL a number comes from, such as `LENGTH(city)`, where the page says how the number came to be.

### Changed
- Claude writes the method as whole sentences that say what is done to what, and only as many as it takes.

### Fixed
- Pressing a number that is not made of rows, such as the length of a city's name, shows how it was worked out. It showed the customers in that city, which have nothing to do with it.
- An answer with several names no longer lists them over a chart that has the same names and numbers.
- On a phone the first column of a table has the lines between its rows.

## [0.8.9] - 2026-12-29

### Changed
- The front page of the simple view has the question and the figures, and nothing else in the way. What you have asked before and all other links are in two closed lines at the bottom. A source that was not loaded is still named on the page.
- The period on the front page is one list. The way back to each answer's own period is in it, and no longer a line of its own.

## [0.8.8] - 2026-12-29

### Fixed
- Every chart says what its numbers are, unless its title or an axis already does: "Longest city names" now has "Letters in the name" over its bars. This holds for all kinds of charts, in both views, in reports and PDF, and in a chart saved as a picture. A list of names says it too.
- A chart that shows every name no longer has "6 others" over it.

## [0.8.7] - 2026-12-29

### Added
- havn copies the warehouse to `_backups` before a new version changes its tables, and keeps the two newest of these copies. Without room for a copy it upgrades anyway and says so in the log.

### Fixed
- A question in the simple view that could be read in several ways: Claude now compares what the readings come to before it picks one, leaves out cancelled rows, and counts one thing written in several ways as one. When two readings are equally good, the text under the number says which one was used.
- A follow-up such as "and Bergen?" replaces the place in the answer and no longer adds to it.
- A top list of things without a name, such as lifts, no longer adds up two that share an address.
- On DuckDB 1.5, which Python 3.10 installs: psql can list tables and columns, and a query stopped by the time limit says so.

## [0.8.6] - 2026-12-29

### Added

- **Press a number in a report to see what it is made of.** In a draft and in a
  report that is ready, a figure and every amount in a table open the rows
  behind it, as they stood at the end of the period. Columns can be sorted while
  reading, without changing the report or the paper. This holds for people who
  are signed in, not for links.
- **What was owed on a date in the past.** A report for October has what
  customers owed and what was overdue on 31 October, worked out from the ledger
  and the invoices, and the total is held against the balance of the ledger.
  Under **Our rules** you choose whether a payment counts against the invoice it
  was posted on or against the oldest first. A change is said under the numbers
  it moves.
- **Choose what a part of a report shows.** Under **Customize** the figure, the
  comparison, the note, the chart, the table and each of its columns can be
  taken away one by one. "All rows on paper" is its own tick. Another is for
  every amount in the report with two decimals.
- **A report with nothing in it to begin with.** It can be made without the
  language model and without answers, and be filled afterwards.
- **What changed since last time.** A draft, an earlier version and "The numbers
  are updated" on a dashboard say which figures moved, from what to what. A
  report that was prepared again says which version it is, also behind a link.
- **Lock the month from the report.** A draft about a month that is not locked
  says so by **Prepare**, with a button that locks it.
- **A dashboard has one layout for both views.** What you move, resize, add or put
  on another tab in the simple view stands so in the engineer view, and the other
  way. Tabs, filters, saved views and pressed marks work in both, and undo goes
  back through both. "Own arrangement in the simple view" under "More" gives that
  page places of its own. A dashboard nobody has arranged flows as before.
- **Say where the period goes in your own SQL.** `WHERE {{period order_date}}` puts
  the period of the dashboard in the step of the query that has the date. Before,
  a query with several steps failed on the page although the preview drew it.
- **Choose how a column of a table is totalled**: a sum, an average, nothing, or
  worked out again for all the rows. A margin or a variance in per cent is worked
  out again by itself, where the cell was empty before.
- **The total of a difference follows from the two beside it.** Sales against budget
  is all sales against the whole budget, also the sales no product group was given
  for. A month that has only one of the two is left out, and a line says which rows
  have only one of them. The page of an answer, the front page, a dashboard, a report,
  a link and Excel have the same total. Where havn cannot tell which columns belong
  together, that total is left out.
- **Press a customer in one chart, and charts on other tables follow.** The project
  has relations between tables, in `relations.yml`. havn suggests them from your
  models and from the names and values of the columns, and you turn them on under
  "Relations" in the engineer view. It also works for tables that are already added
  up per month, when the parts come to the same total. A chart that does not follow
  says why, in both views.
- **See the rows behind a mark.** The other mouse button, the menu key, or a finger
  held on a mark opens a card with "Show the rows behind", "Show only this on the
  page" and, on a dashboard with several pages, "Open Customers with this".
- **Put a filter on the page**, where it is moved and sized like a chart, as buttons,
  an open list or a slider, in the colours of the dashboard. It can start with a
  value, such as "This year", and you choose which charts follow. The strip over the
  page is still there. It is the same in both views and on published pages.
- **Pick a figure from `metrics/` in the visual builder**, with how it is split and
  per which step of time. The chart changes when the metric is changed.
- **Print a dashboard on one page.** "Print or save as PDF", or Ctrl+P, shows the
  sheets before they are printed, in both views, on links and on published pages.
  Choose one page or a readable size over several. Cards are never split, tables
  with more rows than there is room for follow in full with their total, and the
  page keeps its colour. A4, A3 or Letter, either way up.
- **Say that you have checked the figures.** The page says once which figures are
  not checked, and not on every card. "I have checked them" puts your name and the
  date there, until the way they are worked out is changed.
- **The change on a number can be shown** as per cent, percentage points or the
  plain difference, in the settings of a number card.
- **A saved answer is committed.** Where the project has a Git repository, saving
  an answer in the simple view commits the files the answer wrote, in the name of
  whoever saved it, and nothing else that lies there. The page says which commit.
  An administrator turns it off under "Our rules", "For whoever maintains havn"
  (`commit_answers: false` in `simple/settings.yml`). A pull in Ship now merges when
  both sides have commits and Git has not been told how to join them.
- **An answer names a table that says something else.** When there is a gold table
  about the same thing with other numbers, the answer says so with its newest
  number, and "Read it from there instead" uses it.
- **You decide how many names a chart shows.** A pie of eleven cities showed
  six and "Other", with no way to change it. That is still how it starts. In
  both views you can now choose any number or all of them, whether the others
  are added together as "Other" or left out, and the colour of "Other". A chart
  with names both along the axis and in colours has a number for each. It holds
  for every chart with names, also in reports, on published pages and in PDFs.
- **Press a mark once and its label stays.** It gives the name, the number in
  full and the share of the total, until you press somewhere else. Pressing
  "Other" lists what is in it. From the label you go on to the answer, to the
  rows behind the number, or show only that name on the dashboard. It works
  with mouse, finger and keyboard on every chart type.
- **Unit tests run before a model is built.** They only ran with `havn test`
  and `havn check`, so a job replaced yesterday's tables although a test had
  failed. A model with a failing test is no longer built, nor is what reads from
  it. Their tables stay as they were and the run is red, with the name of the
  test. Untick "Run unit tests first" on a job to build anyway. There is also
  `unit_tests: false` for a stream, `havn transform --no-unit-tests` and
  `quality.unit_tests_before_build: false` for the project.
- **A backup every night.** `havn serve` takes one at 03:30, checks it, and
  keeps the last seven. If the disk has too little room it skips the night,
  removes nothing and says so on Home. **Back up now** is on Home and in
  Settings, where administrators also change the time or turn it off. This
  holds for projects you already have.
- **A job can start after another job.** Write `after nightly-load` as a schedule,
  or choose "After a job" in the schedule wizard. It starts when the other one has
  succeeded, whoever started that one.
- **Choose what a click in a chart opens.** A chart set to "This chart shows
  only that" can now be divided by something else when it is clicked: March
  into its product groups, a product group into its days, and at last the rows
  behind it. Up to five steps, chosen in the widget editor. The path above the
  chart leads back to every step. It follows the filters and the period of the
  page, which the old one dropped. A chart where nothing is chosen works as
  before.
- **Copy the look** of one widget to others, in its menu while a dashboard is
  edited. Colors, background, text size, grid, legend and labels go to the ones
  you tick. How numbers are written goes along if you say so. One Undo takes it
  all back.
- **A second axis**, for a line of a combo or line chart with its own SQL. It is
  off until a line is ticked under "Second axis" in the widget editor. A
  percentage is written as one there. Reports draw it the same way.
- **Make your own tokens** in Settings, for programs and commands on another
  machine. A token has a name and an end, is shown once, and can be withdrawn.
- **Turn on Power BI and Tableau in Settings.** Administrators find a switch
  there. It is off from the start, because it opens a port, and it says who can
  connect. `--pg-port` works as before.
- **New projects give each Git branch a database of its own**, so work that is
  not merged never reaches the numbers everybody reads. Older projects are
  asked once on Ship and are not changed; `havn branch enable` does the same.
  A server with sign-in still has one database for all branches.
- **Ship says which branch the numbers come from**, how far it is from the main
  branch, and which tables the main branch would not have given. The top bar
  names the branch on every page, in yellow when it builds into the shared
  database.
- **Queries can be saved under a name**, with **Saved** on the Query page. Only
  you see yours.
- **An editor can be kept from Python.** "Cannot run Python" is one choice on
  an editor under Settings. Such a person builds models in SQL and masks hold
  for them everywhere.
- **One line for each name** can be chosen in the widget editor for a line or
  an area chart of a saved answer. Before, it drew their sum.

- **Shared costs are divided one way.** The same question could give different
  results, because the language model chose how to divide costs that belong to no
  single product, customer or department. The first saved answer that divides
  them now settles how, in plain words that stand with the company's own rules and
  under every such answer. Ask for another way in words, or change the rule.
- **Answers come sooner.** Claude Code is asked to think less, which
  `ai.wizard.builder_effort` and `ai.wizard.router_effort` in `project.yml`
  change. A plan that is put right is no longer written once more from the
  start: the model gives the parts that change. How two sources are joined is
  read from the SQL when the plan does not say it. The time the page says it
  usually takes follows the last three times.
- **A list of customers, suppliers, products or employees has their names**, also
  when the names are hidden from the language model.
- **Your own dates are written like all other dates.** "1. des. 2025" instead of
  the device's "12/01/20", and the last one starts on the last day there are
  numbers for.
- **"Who has stopped buying"** means nothing in the last 90 days, unless you say
  another time, and the page says so.
- **"Follow this number" keeps that number.** The sales figure havn shows on a new
  front page is saved as it is, from the same source, with a point for each day
  or month, at once and without a language model. Until then it stays on the
  front page also after the first answers are saved, and says which system it is
  from.
- **Fewer plans are sent back to the language model.** What the server can put
  right in a plan by itself it puts right, and the reasons for those that are
  refused are kept in the session. When no calculation holds, the question that
  failed is not offered again as the first suggestion.
- **Rounding is no warning.** A total that differs from its control by less than
  one, and by less than a millionth of the amount, is a check that agrees and
  says how much was rounded.
- An answer shown as a table has its names and numbers on the front page too.
- On a phone the button that makes a link, saves a report or saves a number stays
  at the bottom while one reads the page above it.

- **One name, several numbers.** When sales, margin, cost of goods or another
  common name stands for different numbers on a page, a line under the figures
  says so. It opens to where each number comes from, both for the same dates,
  and the amount between them. The one who changes an answer is told where the
  same name still means something else, and a meeting report says it in the
  section it concerns.
- **"How it was calculated" says when it is out of date.** If somebody changed
  the models of an answer after its text was written, the text begins with that
  and with the accounts that count now, and can be written again.
- **All the rows behind a number.** They come newest first, the page says how
  many there are, and the ones past the first 500 are loaded when you ask for
  more. The sum is worked out over all of them. For a balance the page says what
  it was before the month and what the month did to it.
- **Overdue begins the day after the due date.** A new calculation that counts a
  bill as overdue on the day it is due is sent back, and one that already does
  gets a warning.
- **A check is about the period you read.** The totals of the books were compared
  for all months together, so a voucher in the wrong month passed. Each month,
  week or quarter is now compared too, and the check names the one on the page:
  "Oktober 2026: begge gir −68 698,16". Where that cannot be done it says that
  the months were checked together. Every number is worked out again from its
  rows, or the check says how many were. The list of checks says what they do
  not test.
- **Groups of few people are not shown.** When an answer is about persons, such
  as absence or pay, the number of a group with fewer than five is replaced by
  "Too few to show" in the simple view, also in reports and downloads. The
  persons are counted through the models, so a table with one row per department
  is counted by those it is made of. When it cannot be told how many they are, no
  number is shown. The controls of such an answer say only whether they agree. Power
  BI, Excel and Tableau get such rows with the hidden columns masked, and the page
  says so. An administrator changes the number under Settings.

- **Undo and redo for everything on a dashboard in the simple view.** Names,
  order, sizes, colours, tiles and changes made in words can be taken back a
  hundred steps, with a button or Ctrl+Z, and done again. What somebody else has
  changed since is left alone.
- **A colour of your own.** It stands last in the list of colours, and one you
  have mixed stays there for every chart on the dashboard.
- **A tile can be calculated in another way by asking for it**, and keeps its
  name, colours, size and place.
- **A number says which time it is of.** A card named after a month stays in
  it, a number without dates says the day it is as of, a period that is still
  running says until when it is counted, and a highest, lowest or average says
  that it is one. A page opened from a card says so when it shows another number.
- **The text by a number says what moved it, or that the numbers do not show
  why.** havn reads which customers, products or accounts the change came from,
  and which months in a row went the same way. The language model gets those
  figures and may not guess at a cause.
- **People without the right to connect systems can upload their own files**,
  change them and take them away again. For anything that needs a password they
  can ask an administrator, who sees it on the front page.
- **"What happens to the data?"** says where the data is, who sees it, what the
  language model gets and how long it stays. It is under Settings and
  Sources and can be opened before a file is uploaded.
- **One press from the question to the number.** The plan is no longer a page of
  its own to approve. It is folded under the number, with what you answered along
  the way. It still comes first when the question uses hidden columns, and
  administrators can have every plan first under Settings.
- **One number on the front page before you have asked**: yesterday's sales when a
  web shop is connected, otherwise sales in the last whole month from the books.
  Follow it, or take it away.
- **The last step says which files a new answer wrote** in the project, for
  those who may open the engineer view.
- **"Share" on an answer and a dashboard** makes a link for somebody without a
  login, with a QR code and an end date. You see what the reader will get before
  the link is made, and decide whether hidden names are shown. Links to reports
  are made the same way, and what you wrote is no longer changed in them.
  Settings lists every link that works.
- **A dashboard can be printed or saved as a PDF**, on its side, without buttons
  and with no tile cut in two.
- **"More" on an answer and on a dashboard** gathers the name, the front page,
  the engineer view and delete in one place, the same on every screen.
- **A warning when a calculation will stop being right at New Year**, because a
  year was written into it. New answers follow the newest numbers instead,
  unless the question names a year.
- **Dress a dashboard.** In the simple view "Look" has six themes, a background
  colour and five fonts. Text can be read on every one of them. "Write a text" and
  "Add a picture" put tiles of your own among the answers. What a camera wrote in
  a picture, such as where it was taken, is removed.
- **Three widths and three heights for a tile,** under "Customize", and "First"
  moves a tile to the top.
- **Copy a dashboard, and bring a deleted one back.** It lies in the bin for 30
  days, also when it was deleted in the engineer view.
- **A dashboard for a season.** Give it a first and a last day on the front page.
  After that the usual one is back.
- **The dashboard has a period, and so do you.** A period chosen after "Change" is
  for everybody. One you choose while reading is yours, the page says so, and one
  press goes back.
- **Whole kroner everywhere on screen and paper** in the simple view, from a
  thousand up. The rows behind a number and downloaded files have every øre.
  Under "Customize" a tile can show øre or 1000 kroner.
- **"Last 12 months" says that the running month is left out,** and one press adds
  it. The figure then says until which day it is counted.
- **A report says which later months there are figures for** and that they are not in
  it. The figures themselves are not shown.
- **"Our rules" behind the settings:** what a word means in the company, and which
  accounts a group holds. The language model gets them with each question, and a
  ready question that a rule is about is planned anew. The smallest group that is
  shown and whether every plan is shown first have moved there from the settings.
- **Months can be locked** under "Our rules". Their figures then stand still in
  answers, dashboards and reports. If something is posted there afterwards, the
  number says how much, and is not changed. The models and the engineer view have it.
- **The first day of the week** is chosen under "Our rules", and numbers per week,
  comparisons of weeks and weekdays in charts follow it. Answers that count weeks
  inside their own calculation are listed there until somebody changes them.
- **Account names in English.** On English pages the names of the Norwegian standard
  accounts are translated. Tables also have the number and the Norwegian name.
- **A logo.** An administrator can choose a PNG or a JPEG in the settings. It is on
  dashboards, the big screen, reports, shared links and PDFs.
- **Tables can be sorted, searched and added up** in the simple view: press a
  heading, write in "Find in the table", and read the sum of the rows that are left.
- **Fields from the sources** under "Put a figure together yourself": press "More
  fields" to choose among the amounts and columns of the connected sources, also when
  nobody has asked about them. The page is linked beside the question for those who use it.
- **Text size** in the settings of the simple view, in three steps. The text also
  follows the size the browser, iPhone or iPad is set to, in charts and on paper too.
- **Dashboards use the width of a large screen**: more tiles side by side, with letters
  of the same size.
- **Two fingers enlarge** a report, an answer and a shared page. Other pages keep their
  size on a phone.
- **A forgotten password**: an administrator makes a link in the settings of the simple
  view that lets the person choose a new one. It works once, for 24 hours. Password
  fields have an eye that shows what is typed.
- **Told when it is ready**: after a long wait the simple view asks once whether the
  browser may say when an answer is ready. The message holds no figures.
- The simple view offers Power BI and Tableau only where they can connect. Excel is
  always there.
- **Today, yesterday, this week.** The period control of a dashboard in the
  simple view has days and weeks. A week is compared with the same weekdays the
  week before, and a number that is only kept per month says so.
- **The line under a number says what it is of.** A number added up over all
  dates gives the first and the last of them. One that counts to the newest
  invoice gives that date. "The largest" says what was left out. The change on a
  year that is not over gives the sum of the months it compares.
- **A credit note has no good margin.** A percentage of an amount below zero is
  left empty, and a new calculation that shows one is sent back.
- **Copied numbers can be added up.** A table copied from the simple view has an
  ordinary minus and no spaces inside the numbers, so a spreadsheet reads losses
  as numbers.
- **The looks of a tile never change what it says.** Another order of the rows
  no longer replaces the name that stands largest with the sum of all.
- **A check of another date raises no alarm** over a number that is right.
- **An amount says what it is counted in.** "17 451 245 kr" stands once, after the
  large figure, and never on a count, a number of days or a number havn is unsure
  about. When a table is in order of another number than the large one, the line about
  its lowest or largest calls that number by its own name and unit.
- **The others together.** A chart of the ten largest says how many there are and
  what the rest come to. A report has every row, on paper as well.
- **Sums in more tables.** A table with several amounts has a sum on a dashboard and
  in a report. A table with groups can be shown with a sum for each group.
- **Losses are red** in a chart of a result, a margin or sales against a budget. A
  cost that has fallen is not.
- **An Excel file beside every table.** "Download as Excel" gives a real workbook:
  numbers as numbers, dates as dates, a sum that Excel works out, and above it what
  the numbers are and what they were checked against. The rows behind a number and an
  answer opened by a link have the button too. CSV is still there.
- **A source has the name you give it.** "Rename" stands beside each source, and the
  name is used on every page, in the checks and in reports.
- **Sample data says so.** A page made of a sample source or a test server says which
  under the numbers, also in a report and behind a link.
- **What goes when something is deleted.** Deleting an answer says which dashboards and
  drafts it is on, and can take the calculation, the table and the scheduled update
  that nothing else uses. Deleting a dashboard can take the answers that are only
  there, and they come back with it from the bin.
- **How old the unpaid invoices are**: "Overdue per customer" splits the amount in 1 to
  30, 31 to 60, 61 to 90 and over 90 days, and "Outstanding per customer" says how
  much of it is overdue. The rows behind what a customer owes say it for every
  answer, also those made before. A question may have twelve numbers beside each other, so an income statement fits in one.
- **Every number in an answer's table opens the rows behind it**, not only the first
  one, and the rows are those that add to the number that was pressed.
- **The top line of the simple view is on every page and has a menu.** Reports stand
  beside Dashboards, and your name opens settings, light or dark, the engineer view and
  Sign out. It says what you may do. The top line, and on a
  small screen the bar at the bottom, slide away while you read downwards and come
  back on the way up.
- **The simple view is light or dark as the device is**, until you choose. With high
  contrast on, charts have dark text and thick lines.
- **A chart over time names the first and the last month**, and all of them when there
  is room.
- **The rows behind a number say who and what.** Rows with a voucher, invoice or order
  number get the customer and the text from the accounts or the web shop. What is the
  same on every row is said once, above the table.
- **The front page changes only when somebody says so.** A new dashboard no longer
  takes the place of the answers there; it asks, and says that everybody sees it.
  "Take off the front page" brings back what was there before.
- **The big screen has the board that was made**: the same tiles beside each other,
  with the chart under the number and all of it in sight. A row with too little
  height for what it shows gets a screen to itself.
- **A wide table is set tighter** before a column is moved out of sight.
- **"Checked" is said once for a dashboard** and not on every tile. A tile speaks
  up when something is wrong or missing.
- **A meeting report you can shape.** Under each part, "Customize" has the
  heading, the explanation, the notes, the chart, the table and whether the part
  starts on a new page on paper. The report can compare with a budget, show the
  period before for each line, and take a comment on a single line. The numbers
  behind the charts stand at the end. The list of checks is printed when you ask
  for it, and a check that does not agree is always shown.
- **A meeting report from a dashboard**, under "More" on the dashboard or "Start
  from" on a new report. Charts and tables made in the engineer view come along
  and are marked as not checked.
- **Meeting reports as Excel**, beside the print button and on links, with a sheet
  for each part. Earlier versions of a report are kept and can be opened.
- **Company, title and period on every page of a printed report**, numbered parts,
  a list of contents when there are four or more, and who wrote the words.
- **Correct the sentence under a number.** "Edit the text" on an answer keeps your
  words until the figures change.
- **See what came in.** Each data source shows rows, first and last date, vouchers,
  debit and credit. Tables in the engineer view has the same, and "Sync" says
  how many rows and columns it brought.
- **Files kept by hand are read as people write them.** `7:30` is 7.5 hours,
  `1/7-26` a date. The preview says what was left out and lists the cells that
  could not be read. Sheets that look alike can become one table also when
  their headers differ a little.
- **Exports say whose numbers they are.** An Excel file has the company, the period
  and the day over the table and on every printed page. A new export is
  downloaded at once.
- **Changing a dashboard shows the dashboard.** The tiles keep the sizes and rows they
  have when it is read, on a phone too. A press on a tile brings its tools up, one tile
  at a time, and a chart is in sight while its colour is chosen. A new tile takes the
  colours most of the dashboard has.
- **"More" on each line of the list of dashboards** renames, copies and deletes. An
  answer is put on the dashboard you choose, also when there is only one.
- **The big screen** has a cross in the corner, and pages that turn every 5, 10, 20, 30
  or 60 seconds. Text can be "Very large".
- **The rows behind a number begin with what it is made of**: sales, purchases, freight
  and the rest, and what they come to.
- **A number is held against the period before and the same one last year**, on the
  answer, on dashboards and in reports. Pressing a month in a chart says it for that
  month. No percentage is given from zero or from a loss, and a sentence gives the
  amount alone when something has more than doubled.
- **While you wait** the page says how long it usually takes, and what a check found
  while havn puts it right.
- **A number says which day it stands at.** What is in the bank or in stock is as of a
  day and not "in October".
- **The front page is shorter.** With eight saved answers or more it lists five and opens
  the rest. A note takes two lines, and how many there are is said once.
- **What Excel, Power BI and Tableau get** can be read before you connect: the numbers by
  the names of the answers, then what they are worked out from.
- **Small parts of a stack are one part.** Where three or more names each are
  under 5 percent of a stacked chart, they are added together as "Other".
  Pressing it lists them, and choosing how many names to show brings them back.
- **Where a number comes from is said in words.** "The postings in the books from
  Tripletex" instead of the name of a table. Those who may use the engineer view
  see the names as well.
- **The rows behind a number are easier to read.** The headings, the first column
  and the button that closes stay in sight, an empty cell is empty, and the
  vouchers of one day stand in order.
- **A button that cannot be pressed yet can be read,** and the forms for passwords
  and logins say what is missing. "Check again" says when it was checked.
- **A sum and its parts are one bar.** Where one number is the sum of the others, such as
  owed, not due and overdue, the parts follow one another in one bar per name.
- **A company look.** Settings has "Colours and font" beside the logo: up to eight
  colours, a background, a font by its name with one to take its place, and how
  amounts are written. Every dashboard, answer, report and link uses the colours and
  the font, and every card on a dashboard writes its amounts that way until it is told
  otherwise. A dashboard can use another saved look, colours of its own, or havn's
  usual ones, in both views. Text and lines always get enough contrast to be read. The
  looks are in `simple/looks.yml`.
- **A Power BI theme file can be read in** as a look. What it has no place for is
  named.
- **The company's colours stand first wherever a colour is chosen**, with a field for
  the code. Choosing the same colour again works. A waterfall has a colour each for
  what adds, what takes away and the total.

- **An answer opens with the answer** in the simple view. A question of who or
  which gives the names, each with its number, and one line for the rest. No
  total stands over them. The front page,
  links, dashboards, reports and downloads say the same.
- **This year first.** A question without a time is about this year so far. The
  time stands under the title and is changed there.
- **What you have asked before** stands under the question box, saved or not, and
  opens at once. "Undo" brings back a question you stopped and an answer you
  deleted. A link you take back says so to whoever opens it.
- **A source is loaded every morning from the moment it is connected**, and the
  time is changed on the page of the sources. Existing projects are left as they
  are.
- **An answer by e-mail every morning**, from the menu of the answer or from
  yesterday's number on the front page. The mail account is filled in on a form in
  Settings, for Gmail, Microsoft 365 or another, and is kept once a trial has
  arrived. Whoever cannot set it up is not offered it.
- **The front page says what has moved** since you last looked, by name and in
  kroner. A product that sold nothing new is left out, and so is less than a krone.
- **Yesterday is loaded when you open the page** and it is not there yet, once a
  day for each source, for those who may load.
- **Without network the last numbers stay** on the page, with when they are from.
- **Ask about an answer, or say that it cannot be right.** The reply is written by
  the language model from the answer's own figures, which stay as they are. The
  model also tells whether you asked for a change, and takes it for a question
  when it is not sure. You see both sets of figures side by side and choose.
  "Something is wrong" and "Ask more" are one field.
- **An answer says that the language model made choices.** Its assumptions stand on
  the page, with a line that the answer may differ a little if you ask again. A
  report says it once.
- **Show an answer to somebody with one press**, also right after it is saved. It
  makes a link that lasts 30 days and opens the phone's own way to send it.
- **A link can be for somebody.** Give it a name, and see when it was opened last.
  Your own look does not count. The numbers follow every day, or stay as they are
  now if you choose that.
- **The top line leads to what there is.** "Answers" lists every answer by name.
  "Dashboards" and "Reports" stand there from the first one, and at the foot of the
  front page until then.
- **"Make a dashboard for me" makes one at once**, of the answers you have and, when
  they are few, of ready questions. "Say what it is to show" is the way to choose.
- **The rows behind a number are a list on a phone**, with who, the day and the
  amount. All the columns, search and sums are one press away.
- **What is seldom done is behind "More"**: "Check again", "Update the numbers" and
  "Add to dashboard" on an answer, and "Disconnect" and the choice of tables and
  columns on a source.
- **Saving an answer asks nothing.** The numbers of a source without a schedule
  are updated every morning. The page says so and lets you change it.
- **The simple view says when yesterday is not loaded yet**, when it will be, and
  loads it when you ask. Sales of a day are compared with a usual one of the same
  weekday. When a company has both a web shop and books, a number says which of
  them it is from.
- **A question asked without network is kept** and sent once when it is back.

### Security

- **A masked column cannot be read from the order of the rows.** Somebody who sees a
  column masked could save a model with `row_number() OVER (ORDER BY salary)`, and the
  rows came out in the order of the salaries. Windows, `DISTINCT ON`, `ASOF JOIN` and
  a sort in a subquery, a view, `LATERAL` or a join in brackets are refused now, and
  the message says why. A column that is worked out from a masked one shows `***` in
  every row, also where it is empty. A table built before the upgrade follows this
  when it has been built again.
- **"Cannot run Python" holds in more ways.** Models from such an editor may not group,
  deduplicate or key by a masked column, call `error()`, or read the `_havn` schema,
  which holds sums of the columns that are masked for them. Sums and averages of a
  masked column, and a new description of an existing model, are saved as before.
- **The simple view says who can see what is hidden.** Where you invite somebody or
  change what they can do, it says that a person who can ask questions and open the
  engineer view, or connect sources, also sees what is hidden from others.
- **What the preview of a file covers is covered in the list of header rows too.**
  Names and national identity numbers stood in full in the choice of header row on
  the same page. The rows of the preview are no longer kept on the server once the
  file is in.
- **Salaries are held back when they are loaded.** A new column that looks like
  pay, absence, health, a birth number or a bank account is masked by an upload,
  an import, a sync or an ingest script, and the load says so. Only administrators
  read it until one of them takes the mask away under Masking. Columns that were
  there before are left as they are.
- **Birth numbers are left out of an uploaded file** unless you choose to have them.
  Names and birth numbers are covered in the preview, and havn asks once more
  before the language model may see them.
- **A question about hidden columns does not stand on the front page.** The page says
  that you were working on one, not what it was.
- **An upload no longer shows where the server keeps its files.**
- **A hidden column of people is now hidden from people too.** Turning a column
  off in the simple view kept it from the language model only, and names, birth
  numbers and causes of absence stood in the answers. Columns of tables about
  persons, and columns you hid yourself, now stand as stars in the simple view,
  in links and in exports, for administrators too. Names of customers and texts
  of vouchers are shown as before, and each column has a choice. An
  administrator can show the hidden values of one answer, which is written in
  the audit log. Outside the simple view nothing has changed, except that a link
  no longer shows such a column when it is read as an administrator.
- **A script cannot get at the server's own files by writing the name in another
  way.** SQL in a script run by somebody a mask or a row policy applies to may
  not open the warehouse file, its backups or `.env`. That was checked on the
  name as it stood in the text, so a name put together from pieces, given as a
  parameter, or written with `file:` or `~` went past it. The check now goes by
  the name DuckDB ends up with. What the system tells of running programs, such
  as `/proc/self/environ`, is closed the same way, and so is `query()`. A name
  that cannot be known before the statement runs is refused with a reason.
- **Passwords of a database no longer end up in the run log.** When a
  connection to PostgreSQL or MySQL failed, DuckDB repeated the whole
  connection string in its error, password included, and havn stored that text
  in the run log, where every reader can see it. Passwords, tokens and
  everything in `.env` are now taken out before an error is stored or shown,
  and an update of the warehouse cleans the rows already there. Backups made
  earlier may still hold them. If others could read the run log, change the
  password. Run `havn connectors regenerate NAME` for each connection you have.
- **A model follows the masks of the person who saves it.** An editor who saw
  a salary masked was refused `WHERE salary > 900000` in Query, and could save
  the same filter in a model and read the names. That is now refused as well,
  also when the column has another name or comes through another model. A script
  that runs under masks can no longer read the file a masked table was loaded
  from. The page where you give somebody the editor role now says that this
  role can read everything, since it can run Python.
- **The link to a meeting report follows the masks.** A report sent as a link
  showed names that a mask keeps from readers. It now shows them masked, also
  through links that are already sent. Whoever opened one before has seen them.

### Fixed

- **"Full database" in Diff works again.**
- **Menus stay on the page.** On a tablet "More" on a dashboard opened outside the
  left edge. Every menu that opens from a button now moves inside the window.
- **A number says how much of the month it has** when Today, Yesterday or a week is
  chosen and it is only there per month.
- **A report does not talk about another month than its own.** What was written about
  an answer when October was the newest month stood over the number for November.
- **The summary of a report knows which parts it was not given**, and does not say
  that the report lacks them. What customers owed is read as it stood on the last
  day of the period, as in the report.
- **A few colours for many lines go on as darker and lighter ones of them.** "Make it
  all burgundy and pink" coloured two lines of six and kept the others.
- **The check line of somebody who may not see the figures says what was not
  checked**, and not "Every source is checked: Differs".
- **Numbers about many people are no longer kept back by mistake.** "How much of the
  mechanics' time do we get paid for" said that the group was too small, when the
  query picked the mechanics from a list of employees. They are now counted through it.
- **A text says that groups are kept back**, where it could say that there were none.
- **A question about one day or month keeps it on a dashboard.** "What did we
  invoice on 15 October?" showed the newest day there. It now shows 15 October until somebody picks a period.
- **What a chart does not follow is said in full screen too**, and under a low tile in
  the simple view, where it was cut off.
- **A step in the simple view no longer waits for ever.** When the work behind it
  ended without a result, on a full disk for instance, the page went on waiting
  until the server was restarted. It now says that something went wrong and
  offers to try again.
- **Stop stops a build.** The model that is being built is broken off within seconds,
  its table stays as it was, the run is shown as stopped, and the next run starts. A
  scheduled run that is stopped, or stopped while it waits, says so too.
- **The server stops while a build runs or a browser is open.** An ordinary stop signal
  ends the build and the open pages. Before, it could wait for ever.
- **Runs that wait or were skipped are shown** in Runs and Orchestration, with what they
  wait for. Before, only the server's log had it.
- **A join that no longer finds its rows is told of.** When a column is empty in every
  row and had values in the build before, the build, the front page and every answer
  built on the table say so. A check that holds only because the column is empty is a
  warning and not a pass.
- **An older answer says when its model has changed.** This counts for changes made
  after the first start with this version. An answer whose text names last year as
  the newest says so when the data goes into the next.
- **The front page checks a figure again after a new build** before it says that the
  figure differs. It showed the finding from before the build beside the new figure.
- **Runs no longer calls every table new** when the job loads data first, and
  `havn perf` shows no row count for a view instead of 0.
- **`havn query` on a branch finds models that only the branch has built.**
- **Rewind says that loaded tables are not kept**, where it only said that there was no
  snapshot.
- **"See what came in" adds up amounts only.** The numbers of employees, orders and
  invoices in a file were added up as if they were money.
- **Whole kroner add up in one way everywhere.** A change was worked out from
  exact amounts in one place and from rounded ones in another, so 1 in the last
  digit could differ between a report, an answer, a dashboard and the paper.
  Every amount is now rounded by itself, from the exact number, by the same rule
  on the server and in the browser, and percentages have one decimal. Where a
  sum differs from the lines above it by that, the table says so. **With
  decimals** shows them all.
- **Sentences beside a number said things that were not true.** "Of which
  overdue" had a larger amount than the total, the oldest invoice of all stood
  beside the largest customer, "7 others" were eight, and a rise was dated from
  the wrong month. Each is now worked out from the rows on the page.
- **The rows behind a number no longer use the number itself as proof.** An
  answer that reads a finished table goes on down to the postings or the
  invoices. Where that cannot be done, the panel says so. The same line twice on
  one order is said under the number, and is not corrected.
- **An answer says which date it goes by** when another answer goes by another one,
  such as the date of the order or of the invoice.
- **Shares have a total.** A margin or a deviation in per cent has the one of all
  the rows on the line with the sums, also in Excel, where sums are formulas and
  the headings have filters.
- **Subtotals that were asked for are there from the start**, the months of a
  series keep their order with the one asked for in bold, and groups are shown
  without the number they are sorted by.
- **A check that failed and agrees now says what was done**, and a new name on a
  source is used in the checks that were already made.
- **Enter no longer saves an answer** when somebody types while no field is
  chosen.
- **"Edit" opens the query that is saved.** A widget made in the builder and then
  changed as SQL opened with the builder's old query, and saving a new colour
  wrote it over yours. It opens as SQL now, and stays yours until you change
  something in the builder.
- **The preview of a widget fills its space** and shows every setting as you change
  it, with the units the page writes in the title.
- **The preview of a chart shows the number the dashboard shows.** It left out the
  period and the filters of the page.
- **The change is said beside the number**, not in place of it, on answers that
  compare with last year. Shares move by percentage points also when they are
  written with a pattern of your own.
- **A card says so when its numbers cover fewer months than the page.**
- **The dates in a card's title follow the filter** and the month that was pressed.
- **A link without names shows the same total** as the dashboard.
- **The appendix of a printed report** writes the numbers as the chart does, has a
  total where they add up, every row of a long table and no buttons, and fits the
  paper. A long table from a dashboard shows its first ten rows in the report.
- **Settings, Masking says who sees a column hidden from the language model**, and
  has a button to hide it from people in the simple view too.
- **A page no longer scrolls sideways on a phone** when a table is wide.
- **Press a number in a table on a dashboard to see the rows it is made of**, in the
  simple view, for tables that show a saved answer.
- **A total for each customer, group or month inside a table**, in both views, on paper
  and on links.
- **Drag over cells in a table for their number, sum and average**, in every table.
- **Ask for a line of text on a dashboard** in your own words, also when a new one is made.
- **More can be set on a chart and a table**: the numbers on an axis, slanted names, a
  logarithmic scale, text size in points, totals over stacked bars, and for a column its
  name, side, width and a bar behind the numbers. Both views draw it the same way.
- **A chart with SQL of its own can be dressed in the simple view too**: its colours,
  its numbers at the marks, the place of its key and its text size are under
  "Customize". What was set in the engineer view stays.
- **Press a name in the legend to hide it**, and twice to see it alone.
- **A printed meeting report takes fewer pages.** Short parts share a page, a small table
  stands beside its chart, and checks that agree are said once.
- **The engineer view's "Reports" is called "Subscriptions"**, so that it is not taken for
  the meeting reports of the simple view.
- **"Usual" in the look of a dashboard says what it is**: the font, the colour and the size.
- **The card at a pressed mark no longer covers** the title and the number of its chart.
- **The dates in a title are right when a month is pressed** in a chart with SQL of its own.
- **A line across the page that is moved to the top** pushes the rest down, without a hole.
- **The preview in the widget editor uses the font and colours of the dashboard.**
- **A month that is running is not the headline.** "31.1% in December, so far" was
  the large number of an answer per month. It is now the last whole month, and
  the chart says that December is not over. A question about the month that is
  running still gets that month.
- **A month without data says so.** When one of two sources has nothing for a
  month, the month stays in the chart and a sentence names it.
- **A hidden column is not called missing.** A column that is masked was reported to
  the language model as empty on every row, and the answer then said that it was not
  there. The model now knows that it is hidden, and says so when it goes round it.
- **Ask suggests whole questions.** "Now per quarter" is now "Revenue by quarter
  this year". The page also says when to use the simple view and the AI review.
- **Amounts such as `196 000,00` in a CSV file come in as numbers** in the engineer
  view too. A column that is text in the table already stays text.
- **A number chosen for a new widget is added up.** Before, it was shown value by
  value.
- **Going one step back keeps the file and what you typed.**
- **How often the numbers are updated** says it when they come from a file, which
  only changes when you upload a new one.
- **A meeting report says when it stops before the newest numbers**, takes a balance
  from the end of its period, and names the highest month right.
- **The å stays in the names of downloaded files.**
- A tile dragged onto another on a dashboard takes its place. It could land one
  place later.
- **Cancel works without a network.** The page says that it waits for the
  network instead of counting on, lets go at once, and stops the work when the
  network is back. Pages that could not be loaded try again by themselves.
- **A colour for the whole chart reaches the whole chart**, also where single
  names had been given colours before. The page then says what was changed.
- **The largest thing on the page is the answer.** A question about which one
  gives the name with its number beside it, and an answer with several numbers
  says which one stands largest.
- **Numbers are not cut at the edge of a table.** A column that is only partly
  in view is shown when all of it is, and the page says how many there are.
- **What a number leaves out stands beside it** in full on cards, and follows it
  into meeting reports, their links and PDFs.
- **A change in a percentage is given in percentage points.** From 40.7 to
  34.5% was shown as a fall of 15.3%.
- **A budget that is missing is not drawn as 0**, and sales for eleven months
  are held against the budget for the same eleven.
- **Merged cells in Excel** give their value to every row they cover, and the
  preview says how many rows that is.
- **Absence, shifts and pay are recognised in more spreadsheets.** Absence is
  hidden when the sheet names people in any way, a column with nearly the same
  name as a hidden one is hidden too, and the page no longer promises that all
  personal data was found.
- **Norwegian letters in SQL stopped a script.** A query with æ, ø or å in it
  could end in "string index out of range" for somebody a mask or a row policy
  applies to.
- **A table that was put back stays that way.** "Restore to this point" was
  undone by the next scheduled run, since the SQL was still the same. Builds
  now leave a restored table alone until you press **Release**, on Home or in
  the DAG, or run `havn release`. The question before a restore names the job
  that builds it next. `havn restore --no-hold` works as before.
- **A file that changed on disk shows both versions before you save over it.**
  The editor also reads the open file again when Git, a merge or a branch
  changed it, so a discarded line no longer stays on the screen. Notebooks
  have the same check.
- **Row counts on runs match the tables.** A view no longer says "0 rows", and
  the change in rows is counted from the last build that succeeded, not from
  the run before, which may have failed.
- **Diff follows a change downstream.** A table that reads a changed model is
  compared with the changed rows, and counted as "will change". It was listed
  as unchanged. `havn diff --against` lists those tables too.
- **Search opens the name you typed.** An exact name always comes first, also
  when a longer one was used last. A table picked in the search opens.
- **All pages count the same models.** Quality counted deleted ones and called
  them fresh. A model without its file now says "File gone", and is no longer
  counted, also in the metrics.
- **The simple view knows every source.** A source added in the engineer view
  or loaded by a script is counted, shows when it was loaded and has "Load
  now". It said "data loaded never" before.
- **An invoice number is cleaned once.** The bronze models trim invoice and
  organization numbers, so a stray blank no longer moves an order to another
  month. A plan from the language model that types the same group names in two
  models is refused.
- **Amounts are shown in the project's currency.** A number shown as currency
  said USD when no code was written. It is now `currency:` in project.yml or
  in Settings, else that of the accounts. When neither says, the amount has no
  currency. Write USD in Settings if that is what your numbers are in.
- **A check that did not run is not counted as passed.** Home said "38/38, all
  passing" beside a model that failed to build. It now says "35/38, 3 not run",
  and Quality says why.
- **SHOW TABLES lists every schema.** It answered 0 rows, since DuckDB looks
  only in the schema "main".
- **Times agree with the clock on the wall.** With the server and the browser
  in different time zones, a build of two seconds ago was "1h ago". Every time
  now says its offset, also in the API.
- **A conversation in Ask is still there** after another tab or a reload, and
  the last 14 days are listed. The server keeps the questions and how they were
  answered, never the numbers.
- **Lint only reads.** "Fix lint issues..." shows what changes in each file
  before it changes anything. The steps in the run menu are tick boxes, and the
  button says that a full run exports too.
- **The file tree stands still** while somebody works in it.
- **One count of columns without a choice.** A masked column has nothing to
  choose, and the page for a source no longer counts it.
- **A filter no longer breaks a chart it does not fit.** The chart keeps its
  numbers, is dimmed and says "Not filtered". A chart that is clicked keeps its
  bars and the others follow, a month also where the date has another name. The
  widget editor has what a click does, and which filters and charts a widget
  follows.
- **Cancel stops the query.** It only stopped the page from listening, and the
  server worked on until the time limit. Closing the tab stops it too.
- **A heavy query no longer holds up everybody else.** Starting a build beside
  one, or tidying the file after a build, waited for it to end, and all other
  pages waited too. A run that did have to wait now says how long and for what.
- **The command line works while `havn serve` runs.** Commands that read,
  build, check and list go through the server, with a key that only the user
  who runs the server can read. They used to stop and ask for a token.
- **The port for Power BI and Tableau closes at once** when it is turned off.
- **What a job builds at night can be gone back to.** Rewind only kept what was
  built by hand and by streams. Jobs, the file watcher, branch builds and
  deploys to the project's own warehouse are now on the timeline too.
- **A chart beside a long table can be seen whole.** In the simple view it was
  stretched to the height of the table, up to twenty screens.
- **A table on a dashboard says how many rows are out of sight.** Rows could be
  hidden behind the total with no sign of it.
- **A project has its history from the first day.** `havn init` makes a git
  repository with a first commit, and one press does it for an older project.
  Passwords, warehouses, the `data/` folder and large files are left out. A
  commit made in the browser has the name of the person who made it.
- **One list shows everything that starts by itself.** Streams, jobs, reports, the
  nightly backup and live models, with time, time zone, next time and last run,
  under Settings, Scheduler and in Orchestration. It says when no scheduler runs.
- **The next run of a job is shown for the time zone the job runs in**, and an
  interval can be chosen in the schedule wizard again.
- **Each table is built once a night, however many answers use it.** An answer over
  two sources was built in both sources' jobs at the same minute. A new answer now
  joins the job that already builds what it stands on, and doubled jobs become one.
- **The scripts for Tripletex and the sample company use the code in havn.** They
  had a copy of it, so a correction never reached a source that was set up
  already. Tripletex also fetches only the last three months again, older months
  with an unpaid invoice, and everything once a week. Scripts that exist are left
  as they are, and the list of connectors says which ones have a copy.
- **The query page runs the statement the cursor is in.** With several statements
  in the box it refused them all. Marked text runs as before. Administrators can
  also drop a table there, after a question that says what builds and reads it.
- **A model whose table has been dropped is built again.** The next run skipped it
  as unchanged.
- **Several files can be open in the editor.** A second file replaced the first, and
  its unsaved text had to be thrown away. Each open file now has a tab and keeps
  its unsaved text.
- **A chart of a saved answer has its number over it in the engineer view
  too**, with its dates, the numbers beside it, and the line that says a month
  is not over. They were only in the simple view.
- **A color rule on a table colors the cell in the engineer view.** Only the
  text changed there, and the simple view had the background.
- **A dashboard that is arranged differently in the simple view says so** beside
  the way there, and saving it in the engineer view leaves that arrangement
  alone.
- **The SQL box** on the Query page has line numbers and colours, and an error marks its line and has a button that goes there. The chart editor uses the same box.
- **A word from Snowflake** and other databases is answered with what it is called here, such as `iff` and `if`. There is a page about it, Coming from Snowflake.
- **Scrambled passwords and tokens** cannot be read by a query any more, not by an administrator either, and a model cannot carry them out.
- **A hidden value** says "hidden" and has a lock in the column's head, instead of looking like an empty one.
- **SQL words in the model editor** all have the same colour.
- **Excel files can be uploaded** under Data sources, with a choice of sheet, and every file field in a connector has "Choose a file". A path is from the project's folder, also for the CSV connector.
- **A connector's schedule builds only what reads its tables**, and the last step says when it runs, what it loads and which models it builds. Before, it built every model. Streams that exist are unchanged. The new selector `source:landing.orders` can be used wherever models are selected. An emptied schedule is now none.
- **It is plain whether anybody is told when a job fails.** Settings, Alerts says so in yellow when nobody is, and has Save. The job form has who to tell, the time zone, targets one can type and what will be built. `notify` in a job file now has effect. A load in a scheduled job is tried twice more when the source has a short break.
- **One sees what runs now, who started it, and can stop it**, on top of Observe, Runs and in History on the Query page. Stop and Cancel now stop a job and a script too; before, they did nothing for those.
- **Every run says which job it was, who or what started it, the exact time and the planned time.** Loads by hand are in the list. A cancelled run is called that.
- **A dashboard says when its numbers are not in any schedule**, and Orchestration lists the tables that nobody refreshes.
- **The words of a query are for the person who ran it and administrators** in the list of what runs. Any viewer could read the first 60 characters of everybody's.
- **Changed lines can be read everywhere they are asked about**: staged and new files, every commit in the history, a pull request and a proposal from the agent. Side by side or in one column, and a comment can be put on a line.
- **A merge can be undone from the page**, and so can any commit, with a new commit that takes the lines back. `havn pr undo` does the same.
- **A pull request has one page, Ship.** Git, Reviews is the list and the form for a new one, which now suggests branches that exist and signs with the person signed in. Merges and pulls carry that name too.
- **The agent's review can be kept with the change**, each remark at the line it is about.
- **After a commit, push or pull the page says what was done.**
- **Git does not show the lines of a file with masked values** to somebody who may not open the file.
- **Tables on a dashboard are made for reading**: the report's font, no database types, months and decimals as in a chart. Filters, wrapping and column choice are behind one button.
- **A dashboard filter uses the column that was picked**, also when several tables have one with that name, and its list of values follows. The column is found with a search box, with the dashboard's own tables first.
- **Column names are written in plain words** in tables, Ask, CSV files from a widget and the note about what was pressed. A metric file can give a `label` and a `unit`.
- **A model says who uses it**: the dashboards, reports, saved answers, metrics, exports and notebooks that read it, directly or through another model. The same list is in the DAG, Diff, Ship, `havn impact` and the question before a model is deleted.
- **People in one place**: Settings, Users takes a name, can keep a person to the simple view, and makes an invitation to send when you leave the password empty. In the simple view an administrator can change what a person may do, and take a login away.
- **An access log** under Users shows who gave or took away access, and when: users, masks, row rules, shared links, tokens and secrets. What is done on the command line is in it too.
- **Edit a connection** under Manage Connectors: the settings, such as a path, and the schedule, with the next run in the list. The connection is tested before anything is saved.
- **Regenerate shows what is lost** before it writes an ingest script again, in the browser and on the command line.
- **What moved since you last looked**: over an answer and over a dashboard one line says which numbers are not as you saw them, before, now and the difference, after a nightly update too. Right after "Update the numbers" it says so when none has moved.
- **One number, one table**: when a new answer holds a number that is in a table already, havn says so beside the number, and one press reads it from there instead. Then nothing is stored twice.
- **Click filters add up.** March in one chart and a customer in another show that customer in March.
- **View as...** in the menu of a dashboard shows an administrator the page as a reader gets it, before the reader does.
- **Text on a dashboard without a box**, with a size, a colour and a place of its own. Pictures can stand without a box too.
- **A waterfall can start from a total**, and pause at one in the middle.
- **Rules in a table have a colour for the number and one behind it**, and both come out as you picked them. Before they were pale.
- **One list of databases.** Database Import leads on to Snowflake, BigQuery, Databricks and Redshift.
- **The widget editor is larger, and its preview is the widget as it stands on the page.** Every choice on a column has a heading, "Read as" has effect, and the charts have small pictures.
- **From a chart to its calculation**: the SQL tab of a chart from an answer shows the query and links to the model.
- **In edit mode a click never changes the numbers.** A double click opens the settings, nothing is marked as text while you drag, and a locked widget has no grip.
- **Filter** is in Add widget. Filters stand in the same place on the page and in full screen.
- **Numbers and dates your way.** Charts, KPI cards and the columns of a table take a pattern as in a spreadsheet, can be shown in thousands or millions, and spell dates as you like. Reports follow.
- **Colours stay with their names** when a filter takes some of them away. One colour for all bars, and another for the ones that stand out.
- **The legend can stand on any side**, numbers can be on some series only, and the box at the pointer can say columns that are not drawn.
- **KPI cards** have a size, a position, a colour and a background, and can say that lower is better.
- One axis writes its numbers in one way, and the shares of a pie have the same number of decimals.
- **Tips no longer cover the page**, and can be turned off for good.
- **The editor and `havn lint` mark the same things**, and the light bulb fixes them.
- **Build + upstream** builds what a model reads from first. A table that is missing because it is not built yet is named as that, and the message opens the file at the right line.
- **After a build you see how many checks passed.** Observe, Unit Tests shows how a test went last, also when it ran in the terminal.
- **Files made in another program show up by themselves**, and a new file opens when it is made. A new script never overwrites one with the same name.
- **Unit tests** compare only the columns their expected rows name (`all_columns: true` for all of them), and `havn test --example` prints one to start from.
- **`havn changes list`** shows what was applied when nothing waits.
- **Names are never cut**, in the browser or in the terminal, and each layer has its own columns in the DAG.
- **SQL written by a language model** follows the project's own `.sqlfluff`.
- **Ctrl+K finds everything that has a name**: dashboards, reports, answers, saved queries, jobs, people and settings.
- **Settings has a menu**, with access first. Everybody can change their own password there, by clicking their name.
- **A new mask starts with hiding the whole value.** A hash of something that can be guessed says so. Masking and Governance show which other tables a rule reaches.
- **Secrets no longer show how long they are**, but when they were set and by whom.
- **From a failed run to the tables as they were before it** with one button, under Runs and on Home.
- **An Excel file that was cut off is no longer loaded as an empty table.**
- **Home lists what the simple view warns about**, leaves out failures of files that are gone, and lets you put an entry away until it fails again.
- **The Run menu says what will run**, and whether anything is sent out of havn.
- **A diff names the columns that changed**, and shows each changed row as it was and as it is. The key comes from `@grain`, `unique_key` or `@assert unique(...)`.
- **The watch on strange numbers looks at sums and averages too**, and the Anomalies page says what is watched. The settings under `quality.anomaly_detection` are now used.
- **Every check on one page**: Quality opens on All checks. Sentinel is called Schema drift.
- **A long wait says what it is for.**
- **Groups that are numbered to be sorted ("2 1–30 days") are drawn without the number.**
- **A branch no longer reaches everybody's tables by accident.** On a server
  with sign-in, jobs, streams and live models run main as it is committed, also
  while somebody has another branch checked out, and the run says which code it
  ran. Set `scheduler.branch` in project.yml to choose another branch, or
  `folder` for the files as they are. The first build by hand on a branch asks
  first. After a merge the server goes back to main.
- **`havn branch` and `havn transform` on a branch work while the server runs.**
  Beside a server with sign-in, `havn transform` on a branch builds into a
  warehouse for that branch. `--shared` builds into everybody's tables.
- **Stop stops.** A query that was stopped, or ran out of time, was sent again
  by the browser and started over. A script that slept, waited for a program or
  for an address ran to its end. Both now end, and the run says who stopped it
  and what had been written.
- **Alerts by e-mail.** `alerts.email_to` lists who gets them, through the same mail server as reports. An administrator fills in the server in **Settings > Alerts** and sends a test from there; the password goes to `.env`. A contract's `notify` and a job's `notify` can say `email` too.
- **An alarm for a run that never started.** When a scheduled stream, job or report has not started 15 minutes after its time (`alerts.not_started_minutes`), the alert channels are told, once, also when the server was down at the time and starts again. The same goes for something the scheduler cannot start at all.
- **An address for an outside watcher.** havn calls `alerts.heartbeat_url` every 5 minutes while the scheduler runs and the warehouse answers, so that a service outside of the server can tell when it is down. Only public addresses are called, unless `heartbeat_internal` is set.
- **A contract that names Slack or a webhook in `notify` now reaches it.** The addresses under `alerts` were not used.
- **What is fixed is no longer red.** The Models card on Home counts what fails and what was skipped. The card about a failed run goes when what failed works again, whoever built it, and stays away once it is put away, also after signing in again. An unusual number settles itself at the first later build with a usual one, and Quality says when; the usual is measured from before the strange build, so building the same wrong number again does not settle it.
- **A table that is put back is checked again.** Restoring from Rewind or a version runs the checks and contracts of the table, so what was red about the version that is gone goes away, and what a failed check held back is built.
- **Whoever signs in after somebody else starts at Home**, not on the page the last one had open.
- **Several queries side by side.** Data, Query has a tab for each, with its own answer, and they can run at the same time. A name is changed by pressing it twice. "See rows", a table's Query button and a saved query open a tab of their own and no longer write over what stood there. They are kept over a reload, and a closed one is in History.
- **A cancelled query leaves no rows of the query before**, says "Query cancelled" where the answer would be, and is not listed as failed. Rows that are older than the text above them say so.
- **Explain can measure.** "Run it and measure" shows rows and time for each step. It has the time limit and the Stop of any query.
- **Administrators see everybody's queries** in History, with who, how many rows and how long.
- Types are spelled out over the columns (DECIMAL(18,2), INTEGER). An error about `number(18,2)`, `timestamp_ntz` and other type names from Snowflake, SQL Server and Oracle says what the type is here.
- `havn rewind gold.orders` lists the kept versions of a table.
- The list of completions no longer opens after a paste or an alias, closes when the query runs, and has internal tables last.
- The output line at the bottom is closed until it is opened, and shows the last message. The file list is closed on the Query page, with a button for it. The button at the top says "Run pipeline". A tip no longer appears, or goes away, while you work on a page.
- **Earlier versions of a file, without git.** Each time a file is saved, moved or deleted in the web UI, the text is kept with who and when. **Versions** in the Editor lists them, with the commits where there is git, compares one with what is there now, and puts it back. A text with a password in it is never kept.
- **Undo survives a visit to another page.** The Editor used to forget it as soon as another page was opened.
- **`havn schedule` shows, and `havn schedule start` starts.** Somebody who only wanted to look used to start a second scheduler. A systemd service or a container that runs `havn schedule` still starts it, and logs that the command should be `havn schedule start`. The list has streams, jobs, reports and the nightly backup, all in a named time zone, and starting is refused beside a server that has the project open.
- **Streams and jobs in one list**, under Orchestration and in `havn jobs`.
- **Tables in the terminal.** No name is broken over two lines at 80 columns, and what is piped to a file or another command is whole.
- A mask can leave out named people as well as roles, and several masks can be changed in one go. `havn access export` and `havn access apply` keep masks and row policies in a file for review. A load also holds back what somebody's pay can be worked out from, no longer holds back a date, and says the same in the terminal as on the page. Git marks the files a masked table was loaded from, and Stage all leaves them out.
- A CSV connection can take a folder or a pattern, shows the columns and the first rows before anything is loaded, and lets you choose the types. A job can be started after another one from the form, its unit tests are a step of the run, and its file says each thing once. A run has the same duration on every page.
- Ship: "pull request" is the one name for it, the form for a new one opens where you press, and a build shows the rows that changed with their old values. An AI review reads the changed lines. The merge commits the pull request's record. A deploy has its commit and its person in the list of runs.
- **Go back to a backup from the page.** Under **Settings > Backups** an administrator can go back to a backup while the server runs. The tables become what they were; people, masks, dashboards and the list of runs stay as they are. The warehouse of today is backed up first, and everybody is told in both views. The endpoint `POST /api/backup/restore` now asks for an administrator, and refuses while something runs.
- **Writing tests from the page**: New has Unit test and Contract. A unit test comes with the model's own tables and columns to fill in.
- **Tables** shows the size of each table, when a loaded one was loaded, and the file that makes it. **Docs** has moved from Settings to Data.
- `havn diff` lists the models that would change, and `--all` lists every one. `havn diff` and `havn check` take the same selectors as `havn transform`. `havn check` before a first build no longer fails.
- `havn debug` makes no notebook for a model whose last build was good, unless `--anyway` is given.
- **Rewind** has its runs at equal steps, and a job run says how many tables were held back.
- A file that could not be opened or saved is said above the editor. A failed check on Quality opens its rows or its model.
- **The history on the Query page is still there tomorrow.** It is kept on the
  server for each person for 14 days, in place of in the browser until you sign
  out. Queries that failed are in it, with the reason, and it can be searched.
  What you type in `havn query` and `havn shell` is in it too.
- **Ship compares with what the main branch gives.** When a branch had been
  built into the shared database, "Data changes" compared it with itself and
  said that no table differed. The main branch is now built beside it, and new
  tables are shown as new. When it cannot be built, Ship says so.
- **A run that failed is shown as failed.** A script that ended with an exit
  code, or with an error without a text, was shown in green as "Succeeded". The
  output now has the line of the script where it stopped, and a failed job says
  why on the run itself.
- **A tile named after a month** shows that month as its number, and all the months of
  the period in its table and chart. It showed the one month alone.
- **What was written about a number stays** when a new version only tells the figures in
  other words. Another figure, period or name still takes it away.
- **A changed definition is not an error.** When what a number adds up is changed after
  its checks were written, they say that, and no longer fail in red.
- **An answer with several numbers and a missing name** had two rows for it, one per
  number.
- **Numbers written on a chart never stand on each other**, and all the names stand
  beside a pie. The first date under a chart is left out where it has no room.
- **A schedule takes in sources that were made in the engineer view.**
- **Tripletex without contact** is told as that, not as busy.
- **An organisation number** is written 881 975 216, and an account number without a
  space, also in the preview of an export.
- **A shared link and the print** have the colours of the light theme.
- A part that is nothing in both periods is left out of "What changed the number".
- **An empty widget can no longer be added.** The button waits until there is a
  table, a query or a picture.
- **The widget editor has the same space between everything.** Some settings
  stood further in than others or touched the line below. All the names of a
  chart can be given a colour there, and no longer only the first twelve.
- **"Customize" on a tile in the simple view** holds its order, colours and
  text size with a word beside each, so the row of buttons above the tile is
  shorter. Each colour is shown as it is on the chart.
- **A chart changed from one type to another keeps its rows.** A heatmap,
  a pie and a few others drew nothing or only the first series when the widget
  had been a chart split by colour before.
- **A chart of a long query shows the same total in both views.** The simple
  view added up the first 1,000 rows of it, and the engineer view 10,000.
- **The period you choose for a dashboard is the same in both views** and still
  there after a reload. The engineer view forgot it. A saved view there keeps
  its period too.
- **A presentation leaves nothing out without saying so.** Long lists of bars,
  tables and colour keys ran past the edge of their tile, on a screen nobody
  scrolls. Rows move closer first, and what still does not fit is counted under
  the chart. A chart with many names takes two columns.
- **The label of a chart stands clear of it.** It covered the slices and bars
  beside the one you pressed, and the next press landed on the label.
- **Names in a bubble chart no longer stand on top of each other.** Each finds a
  free side of its bubble, and one with none is named when you point at it.
- **The front page shows the number of names you chose for a tile**, and no
  longer six at most.
- **A check that fails names the row in words**, "mai 2026, Drammen", and no
  longer by the names of its columns.
- **Lists that scroll inside a tile fade at the edge** when there is more below.
- **A table that is gone is said in words** on a tile, and no longer with the
  error of the database.
- **A key figure made in the engineer view can be read in the simple view.**
  Its lines were printed on top of each other. In a low or narrow card in the
  engineer view, on a published page and on a phone the figure was cut in half;
  the card now makes its lines smaller, and leaves out the last ones first.
- **No row of a CSV file disappears silently.** Lines that did not fit were
  skipped, and a file whose first lines looked different could lose them. The
  load now stops and gives the number of the line.
- **Connectors.** The webhook connector never received anything, and does now.
  A REST connector that fetched only new rows replaced the old ones with them,
  and now adds to them. Regenerating a script no longer drops the name of the
  secret, the chosen tables or the schema. MySQL no longer lists its own system
  tables. A load that fails halfway leaves the table as it was.
- **Setting up a connection never replaces another unasked.** `havn connect`
  and the web UI refuse or ask when the name is taken, and suggest one that is
  free. A bad schedule or a setting the connector does not have is refused.
- **Two connections never fill the same table.** A second REST connection, or
  a second database with a table of the same name, replaced the rows of the
  first on every run. Setting it up is now refused, with the name of the
  connection that has the table.
- **People whom masks apply to can run connector scripts.** Those that fetch
  from an address, Tripletex and spreadsheets among them, were refused. A script
  that fetches only new rows still is, and says why.
- **Your own role is shown after signing in.** The page called everybody an
  administrator until it was loaded again, and offered buttons that the server
  refused.
- **A session that ends does not take your work with it.** The sign-in form
  opens over the page, and what you were writing is there afterwards.
- **The only administrator cannot be deleted or given another role.**
- **A run that could not do all it was asked says so.** A stream or a job that
  names a model or a script that does not exist finished as a success. It now
  fails and names what is missing. `havn check`, `havn contracts` and
  `havn test` do the same, and `havn validate` finds it beforehand.
- **Pull requests.** One could not be merged after a review or a build had
  written its record. For a project in a subfolder of its repository, the build
  and a deploy found no models and reported success. Views are now compared too.
- **Files with letters such as ø in the name, and projects in a subfolder,
  are found in git.** They were missing from the list of changes, from
  `havn diff --against` and from what a pull request affects.
- **`havn jobs preview` lists the scripts and models a job names that do not
  exist**, and `havn stream` prints why it failed.
- **Two job files with the same name.** Only the first ever ran. `havn jobs` and
  `havn jobs run` now say that the other is skipped, and why.
- **One webhook that cannot be written no longer holds back the others.**
- **Commands while the server runs.** They ended in a Python error, and now say
  which server has the warehouse open. `havn query --env` was answered by the
  server of another environment, and a copied project folder by the server of
  the original.
- **The error of a failed model gives the line in your file**, and no longer
  the one below it.
- **Start fresh takes the sample's jobs and test with it**, and leaves yours.
- **The first `havn checkpoint` leaves `.env` out of the commit.**
- **A project.yml that cannot be read** no longer stops the web UI. The page
  says what is wrong, and the last settings that worked are used meanwhile.
- **`:memory:` is refused as the warehouse.** Each command got its own empty
  one, so nothing worked after the first.
- **Automatic updates in the simple view** say so when the server was not
  started with `--schedule`, since nothing starts them then.
- **A tablet gets the layout made for touch.**
- **A question where one check failed for two numbers no longer stops** with an
  error. It is put right and tried again, as other failed checks are.
- **Names on a chart with two numbers** no longer shrink to one letter on a phone.
- **"What did we invoice yesterday" is about yesterday.** The answer could show this
  year, with a text about everything since the first day. A day or a week the question
  names is now the time of the number, of the text, of the rows behind it and of a
  tile, and a plan that cannot be read over that time is put right first. A report
  shows an answer that is added up over time for its own period, not for all dates.
- **A question about this year no longer makes a table without the years before.**
  The time belongs to the answer, so next year's page has last year to show.
- **A dashboard shows an answer over its own time until a period is picked.** The
  same product had one number on the answer and another on the dashboard.
- **"Updated" on a number is when its data was loaded**, not when its table was
  last built.

## [0.8.5] - 2026-12-28

### Security

- **What havn notes about a table follows its masks and row policies on every
  page.** Run history kept row counts and error texts of a protected table back
  from a reader the rules apply to, and an error text can quote a value. The
  same facts reached that reader through the live view of a run, job runs,
  contracts, alerts, deploys, versions, pull request builds and their metric
  values, diffs, the schedule history, live models, change feeds and the
  Performance page. They are kept back there too, and a dash stands where a
  number was. A model that was never built counts as protected, since what it
  reads is not known yet. A test now asks every address that answers a read and
  fails when one tells more than it should.
- **Starting fresh never deletes the accounts.** On a sample project with
  sign-in turned on, an editor could press Start fresh and delete the
  warehouse with every account in it, the administrator's included. Nobody
  could sign in after that. The server now refuses while the warehouse holds
  accounts, and while something is running, and the button is not shown.
  `havn clear` on the command line still does it, and says so first.
- **Somebody else signing in on the same browser starts with a clean page.**
  The last query result, the query history, run output, the assistant's
  conversation and open drafts of the person before were still there, with
  values the next one may not be allowed to read. Signing in again as the same
  person keeps the drafts and the history.

### Fixed

- **A dashboard on a big screen uses the room it has.** A chart under a long
  note was squeezed to a line, a list of names was cut through the middle of a
  row with nothing saying that more were left out, and the caption over the
  bars was too small to read from a chair. A long list, and a chart with
  several bars to each name, now get a full row. A list shows as many whole
  rows as there is height for and says how many there are in all, and a tile
  alone on the last page is drawn larger. Charts made in the engineer view
  lost their lower part, dates included, and are now drawn to the room they
  have.
- **The total in a small donut is never smaller than the word under it.**
- **The numbers under a narrow bar chart no longer run into each other.**
- **A list of changes can be read on a phone.** Long sentences in a table broke
  over no line, so a table of two columns had to be dragged sideways.
- **The plan for an answer opens short.** How Claude means to work the number
  out is folded, with a line saying who wrote it.
- **Undo undoes.** Taking a widget or a tile off a dashboard, moving it or
  changing it can be undone and done again in the engineer view, and a tile
  comes back as it was in the simple view. Changes are saved in the order they
  were made, so a slow one cannot overwrite a later one, and "Saved" stands
  there only when everything is.
- **Every control in the widget editor does something.** Dozens did not for
  the chart that was chosen: percentage labels said 100 % on every column,
  reference lines were not drawn on waterfall, scatter, bubble, boxplot and
  horizontal bar charts, and nothing set the range of a gauge or the target of
  a bullet. The editor now shows the settings the chart uses, opens with its
  preview drawn, and a check sets each of them on every chart type and reads
  them back after saving.
- **Tables sort, filter and add up all their rows.** On a dashboard they did it
  for the 50 on the page. A total is left out for account numbers, years and
  percentages, stands at the bottom while the rows scroll, and says so when
  only the first rows were read. Long results are no longer blank below the
  first rows until they are scrolled, and columns are as wide as their text.
- **Notes, pictures and lines work as widgets.** An Image widget had no field
  for its picture and was missing from the simple view: choose a file or give
  an address. A line could never be moved or removed. Notes with headings,
  lists and bold are drawn that way in the simple view, e-mails and PDF files,
  where they showed the `#` and `**` signs. A picture chosen from a file is in
  reports too.
- **A new widget is where you can see it.** It stands beside the last one when
  there is room, and the page scrolls to it. A widget without a title is called
  by what it is, such as "Donut chart", where it was "chart" or "Untitled".
- **A key figure can stand without a comparison**, and shows the currency that
  is set. Its colour rules, and the totals, colour rules and empty cells of a
  table, are in reports too.
- **A pipeline that fails with a long error reaches Slack.** Slack refuses a
  message with more than 3,000 characters in one section, and the error stood in
  it twice, so the longest failures were reported to nobody. Text in angle
  brackets is shown as it is written, in alerts and in reports, and a value like
  `<!channel>` calls nobody.
- **Charts say what is wrong with their numbers.** A pie, treemap, funnel or
  sankey without a number above zero said that there was no data. A bullet chart
  of a loss was empty, and now goes down from zero; its lowest value can be set.
  A key figure whose number is missing showed the date beside it, and one that is
  a date is written as a date. The numbers in a pie's legend stay on one line.
- **A meeting report keeps every check of an answer.** When the data was newer
  than the checks, the report made them again without knowing which source each
  table comes from, and saved that as the answer's own: the check that every
  source is covered was gone, and links were named after raw tables. The trial
  before a source is changed had the same fault.
- **An export holds what was asked for.** Claude added columns nobody had
  mentioned and wrote a month as the date of its first day.
- **The next run of an automatic report is on the day it says.** Its time was
  shown on the reader's clock beside an hour on the workspace's.
- **Amounts in the tables of a report are written as on the dashboard.** An
  amount stored as DECIMAL stood as `1300.5` in a Norwegian report, above a
  total of `10 404,00`. Customer numbers and other codes stand at the left.
- **The default time column of a dashboard is filled in** when a table is
  chosen for a new widget. The setting did nothing.
- **Widgets never cover each other.** After a drag two of them could stand in
  the same place, and the page could scroll on by itself during one. The simple
  view no longer leaves a hole between tiles on a laptop.
- **A published dashboard loads once and keeps its numbers**: a tenth of a
  second on the next visit, where it took one each time. A reader can export a
  widget from its menu.
- **Long ids are not rounded, dates are not a day early in America**, and a CSV
  file opened in Excel shows æ, ø and å.
- **Errors in the engineer view are in words**, without "Error (400)" in front.
- **Charts hold up to awkward numbers.** Numbers of twelve digits squeezed the
  bars beside them to nothing, a ten-thousandth was written 0.000000 or 0, a
  funnel of two hundred steps wrote its names on top of each other, a stacked
  area of one row was empty, a loss counted as progress towards a profit, and
  a gauge of a share always stood at nothing. A donut has a slice for each
  month of a year, each in a colour of its own.
- **A row per month and category is drawn as a line per category**, without
  choosing the column that splits them. It was drawn as one line that jumped
  between them.
- **Number labels that are switched on are written** where the columns are
  narrow. They were left out without a word.
- **Errors in the simple view are written in the reader's language**, without
  "Error (400)" in front, and a lost connection says that it was lost.
- **`-- @pii` and the other lines at the top of a model work after a comment.**
  Behind an ordinary comment they were ignored, and the column was not marked.
- **Copy buttons copy on a server without a certificate.** Browsers keep the
  clipboard from pages over plain http, and the buttons did nothing there.
- **Pressing a table in the Query page's list with an empty editor writes a
  query that runs.** Error messages about a query quote the query as it was
  written and not the one havn wraps around it.
- **An error in a script starts at the script's own line** and names files from
  the project folder. The names in the output open the file at that line.
- **A failed sync shows as failed at once** in the list of data sources.
- **The buttons of a job are in view on a laptop**, and wide tables can be
  scrolled sideways everywhere.
- **A dashboard in the simple view holds 100 tiles.** It stopped at 24.
- **A chart is the same picture in the engineer view and the simple view.** A
  donut picked in the engineer view was drawn as a pie in the simple view, and
  so it went for grouped, stacked, area, combo and other types: the simple
  view had seven forms and turned the rest into the nearest one. Settings such
  as decimals, axis limits, number labels and reference lines were dropped on
  the way, any setting of 0 was dropped in both, and a gauge, heatmap or radar
  over a saved answer lost its type when it was saved. Both views now draw with
  the same components, a chart that the numbers do not fit says what it is
  shown as, and a test compares every chart type and setting in the two.
- **A report shows the charts of its dashboard.** The pictures in e-mails, PNG
  and PDF files knew seven chart types: a stacked, grouped, combo or funnel
  chart came as plain columns, a radar or gauge as a table, and an empty month
  as a zero. Colors, axis limits, reference lines and number formats were
  dropped. All 25 types are now drawn the way the dashboard draws them, and a
  test holds both to the same list of numbers. Text boxes are in the PDF, which
  has more than one widget on a page where they fit, tables say how many
  columns there was no room for, and the PNG has every key figure and not the
  first four. The numbers and dates of a column are written alike, where
  "289615.0" could stand above "72,120.15". Reports from a project with the
  simple view in Norwegian are in Norwegian.
- **A small negative number that rounds to nothing is written 0.** It was
  "-0", "-0.00" or "-$0". Progress towards a goal says 100 % when the goal is
  reached; it did from 99.5 %.
- **A donut with one slice keeps its hole**, and says whose slice it is.
- **Clicking a bar or a column filters the dashboard in every chart** that has
  a name per mark. Charts of an answer with two numbers ignored the click.
- **The box with the numbers at the pointer stays inside its widget.** Near the
  edge it was cut off in the middle of a number.
- **Nothing is said to be missing before it is known.** While lists were on
  their way, or when they could not be read, pages said "No tables yet", "No
  files found", "0 models" or "No masking policies configured".
- **A button that can be on or off has the page's own look when it is off**:
  Edit on a dashboard, the row limit on the Query page and the choices in the
  schedule editor stood in the browser's grey.
- **Typing in the code editor no longer loses or reorders letters.** In the
  file editor, the model notebook and notebook cells, text typed quickly, or
  on a slow machine, could come out with letters missing or in the wrong
  order: the page handed the editor back text that was one keystroke old.
  The editor now keeps what it was typed itself.
- **A run stopped by the check before the build says what stopped it.** The
  check's findings were sent to the browser and dropped there, so the output
  ended with "Pipeline failed" and nothing else. They are now in the output,
  and the card after a failed run names what failed and why, for a model, a
  script or a check, with the line where one is known. Pressing the name
  opens the file there.
- **Such a run is in the history.** Nothing is built when the check fails,
  and nothing was recorded either: Runs and Home showed the scripts before it
  as a successful run. The model is now recorded as failed with the reason
  and the line, a model below it as held back, and Home's Open goes to that
  line.
- **Opening a file at a line lands on the line.** A jump that came from
  another page arrived before the editor was there and was lost, and on a
  phone the bars around the editor settled afterwards and pushed the line
  out of view.
- **The preview of a model shows its rows on a phone.** The result was laid
  out below the editor at a height of nothing, so only the column headers
  showed. While a preview is open it now has the pane, and closing it brings
  the code back. A query's result is scrolled into view when it arrives.
- **An account limited to the simple view is sent there** when it opens an
  address of the engineer view, where it used to get an empty shell. The
  server refused its requests before and still does.
- **A project that started as the sample and has files of its own is no
  longer called the sample.** Home showed "You're running the sample
  earthquake project" with Start fresh, which deletes the warehouse and every
  model and script, on a project holding a connected data source. The banner
  now shows only while the project holds nothing but the sample, the server
  refuses to clear it otherwise, and `havn clear` names the files of your own
  it would delete before it asks.
- **A finished run from before the page was opened shows no success card.**
  A failed one still does.
- **Two job descriptions in a new project are valid YAML again**, and so is
  `project.yml` after starting fresh in a project with a quote in its name.
- **Stopping a query early works for a report tool on the PostgreSQL port.** A
  cancel that came while havn was still planning the statement, as it often is
  for the first query on a connection, was dropped, and the query ran on to
  its time limit.
- A run refused by the check before the build no longer stands in the way of
  restoring an interrupted deploy: it built nothing.
- A view no longer shows "0 rows" in the editor's status line. A stored theme
  name that no theme has falls back to the default instead of dressing the
  page and the editor differently. Secondary text and the accent, green, red
  and yellow of every theme meet 4.5:1 contrast on the page background.

### Changed

- **A meeting report says in one line how each figure was checked.** The list
  opens with a press, what does not agree is always shown, and a printed report
  still has every check.
- **A question can be read while it is written.** The fields for a question, a
  change or an export grow with the text, where a long one ran out of sight.
  Enter still sends it.
- **A page is there when its link is pressed.** The next page is read while the
  pointer rests on a link, the one before stays until it is ready, and going
  back shows what was there. The list of dashboards takes a tenth of the time
  it did, and the first page after a start no longer waits for the server to
  warm up. The front page of the simple view is there before the numbers of
  its answers when those have to be worked out.
- **Pages open without a loading text.** The code of every page is fetched
  while the browser is idle, and a page's data is asked for when the pointer
  or a finger reaches its link. What still takes a moment shows an outline
  after 0.4 seconds. On a local server most pages of the engineer view open in
  under 0.2 seconds, where they took 0.2 to 0.6.
- **A dashboard asks for its widgets in batches, the first screen first**, and
  keeps the results until the data, the rules or the project change, for ten
  minutes at most. A dashboard of 25 widgets that took 2.5 seconds on every
  visit takes 0.3 on the second. Refresh reads the warehouse again. The access
  rules are read once per page and not once per widget.
- **An answer in the simple view says which table holds its numbers**, for
  Excel, Power BI and Tableau, with a link to the page that shows how to
  connect. An account that may open the engineer view also gets a link to the
  model behind it.
- **The rows behind a number open in a wider panel** on a laptop, so all
  columns of an invoice list show without scrolling sideways.
- **The front page of the simple view shows six rows of a list or table**
  beside a chart on a wide screen, and three on a phone as before.
- **A dashboard on a big screen can turn its pages by itself**, every 20
  seconds, and goes on doing so after the browser is started again.
- **Unfinished work on the simple front page says what it was about**, and a
  meeting report's suggestion carries the company name.
- **A step in the simple view that needs a choice says so** when Continue is
  pressed without one, instead of doing nothing.
- The graph opens at a size where model names can be read, on a phone and on
  a very wide graph. Em dashes are gone from the engineer view's labels and
  placeholders.

## [0.8.4] - 2026-12-27

### Changed

- **An incremental model with no `unique_key`, no `watermark` and no
  `incremental_filter` is no longer built.** With the default strategy or
  `merge` it had nothing to replace rows by, so it added every row of its
  query again on each run, and it ran on every run. The build now fails with
  what to set. A model that is meant to add everything each time says
  `incremental_strategy=append`, as before. A model without a key whose
  `watermark` or filter bounds what it reads is built as before, and
  `havn check` warns that its rows are never replaced.
- **Starting something else in the simple view leaves a session that is open
  in another tab alone.** A session still at its first step used to be
  cancelled when the same user began another one, in any tab. A tab now drops
  at once only the sessions it began itself. One begun elsewhere is cancelled
  when nothing has touched it for 12 hours and no job of its is running.
- **`havn transform --skip-check` says that it does nothing.** The option was
  accepted and ignored. It is still accepted, so scripts that pass it keep
  running, it prints one line saying so, and it is gone from `--help`.

### Added

- **`havn users list --json`** prints the users as one JSON list, with role
  and attributes, so a script that creates an account can read it back.

### Fixed

- **A viewer can sort by a name the query gives, when a masked column has the
  same name.** `SELECT id, upper(city) AS name ... ORDER BY name` on a table
  with a masked `name` was refused as sorting on a masked column, though
  DuckDB sorts by the city there. It now runs. Sorting by the masked column
  itself, by an expression over it, and filtering on it are refused as before.
- **`rowid` on a table with a mask or a row policy is refused in plain
  words.** It used to fail with "Query could not be verified for governance:
  Binder Error".
- **A drill check that cannot be made says why in the reader's language.**
  Three messages under an answer in the simple view were English whatever the
  language was.
- **A backup made with `--project` from another folder is found again.**
  `havn backup --project some/folder` recorded where the copy was as seen from
  the folder the command ran in. `havn backup-list` then called the copy
  missing, and `--keep` dropped old copies from its list and left the files on
  disk. The full path is recorded now.
- **No em dashes and no italics in the engineer view's own text**: run log
  lines, tooltips, empty states and table placeholders.
- **The Docker command on the landing page turns sign-in on.** It started a
  server where everyone who could reach the port was an admin.

## [0.8.3] - 2026-12-27

### Security

- **On Linux a governed Python process seals itself, and the kernel keeps the
  warehouse from it.** A script or a notebook of somebody a mask or a row
  policy applies to ran with guards inside Python only, and a native library
  could read the warehouse file past them. With Landlock (kernel 5.13 or
  later) the process is now refused every read of the warehouse, its WAL,
  `.havn/`, `_backups/` and `.env`, and of the server's memory and its entry
  in `/proc`. `governance.isolation: strict` lets governed Python run on such
  a kernel. A file such a script makes or replaces directly beside the
  warehouse can be written and not read back in the same run; folders that
  were already there work as before.
- **The folder DuckDB spills to is kept from governed Python and governed
  SQL.** `<warehouse>.tmp/` holds rows of whatever query did not fit in
  memory, and it was not among the protected paths.
- **A path in governed SQL is checked from the folder the server runs in
  too.** With the server started outside the project folder, a name that was
  not whole was checked against one folder and read from the other.
- **A governed Python process starts without what the server signs in with**:
  the token and keys of the language model, the setup code and havn's own
  tokens. Before, only a script with `# @havn: isolate=true` did.
- **The lists DuckDB keeps of itself leave havn's own tables out** for
  everybody but an administrator: `duckdb_tables()`, `information_schema`,
  `pg_catalog`, `sqlite_master`, `SHOW ALL TABLES` and the rest no longer
  name what is in `_havn`.
- **Stored row counts are not shown to somebody a row policy filters the
  table for**, and stored column profiles and anomaly figures not to somebody
  a mask or a row policy applies to. The first page, the graph, the
  workbench, run history, metrics, freshness, profiles, the generated
  documentation, the list of snapshots and the simple view's sources showed
  the totals of the whole table.
- **What a failed check or a failed build noted about a table is kept from
  somebody a mask or a row policy applies to there.** The text gives counts
  and can quote values. They see that it failed, and a line that says the
  details are kept back.
- **The list of slow queries is for administrators.** `GET
  /api/metrics/slow-queries` gave any signed-in user the queries of everybody,
  with the values typed in them.
- **Encrypted connections to the PostgreSQL endpoint that never sign in now
  make room for others.** The oldest waiting connection was told to close on
  a socket that a TLS handshake had already replaced, so over TLS neither the
  limit on waiting connections nor the limit on all connections held, and
  stopping the server left such connections open.
- **Guesses at a password from many addresses no longer keep the user out of
  where they work.** The limit over all addresses is not applied to an address
  the user has signed in from in the last 90 days.

### Fixed

- **The time limit of a role counts the warehouse's own time over the whole
  query on the PostgreSQL endpoint.** It was applied to each batch of rows, so
  a long result was never stopped.
- **A query on the PostgreSQL endpoint stops when its tool has hung up**,
  within a second, and gives its place back. It ran to the end.
- **A cancel that arrives before the warehouse has started on the query now
  stops it.** DuckDB forgot such a cancel, and the query ran to its time
  limit.

## [0.8.2] - 2026-12-27

### Security

- **A Pipeline Rewind snapshot is no longer shown to somebody the table is
  masked or filtered for.** The sample of a snapshot is read from the
  snapshot's file, which holds the table as it was built, and any signed-in
  user could ask for it. It is now refused for a model that a mask or a row
  policy applies to for the person asking, and for a model that is gone.
- **Files of rows in the project folder are no longer read through the file
  API by somebody a mask or a row policy applies to.** That is everything
  under `output/`, where exports are written, and every file that is not
  code or configuration, such as a seed. A viewer could open an export and
  read the values it was written with.
- **The audit log is for administrators.** `GET /api/audit` answered any
  signed-in user with everybody's sign-ins and addresses and the SQL each
  person had run.
- **A query plan is no longer given for a table with a row policy**, to
  somebody the policy filters. DuckDB plans from what it knows of the whole
  table: a filter beyond the largest value of a column planned as an empty
  result, which told that value, and under a policy that looks its rows up in
  another table the plan counted rows before the policy was applied. This goes
  for the Explain and Profile buttons and for `EXPLAIN` typed as a query. The
  query itself runs as before.
- An error from a query that a mask or a row policy rewrote no longer quotes
  the rewritten SQL, which showed the policy's filter.
- `duckdb_tables()` and `pg_class` leave the row count empty for a table that
  a row policy filters. They counted every row.
- **Ten wrong passwords no longer keep a user out from everywhere.** Failed
  sign-ins were counted for the user name alone, so anybody who knew a name
  could keep its owner out of the web interface, the OData feed and the
  PostgreSQL endpoint for as long as they kept guessing. They are now counted
  for the user name from one address (10 in 15 minutes), and for the user
  name from all addresses with a higher limit (50).
- A script or notebook run for somebody a mask or a row policy applies to can
  no longer read the project's `.env`, by SQL or by opening it. The file holds
  what the server itself signs in with.
- The audit log keeps a query without its comments and with runs of blanks as
  one, up to 2,000 characters, and a hash of the whole when it is longer. It
  kept the first 500 characters as sent, so a long comment in front left an
  entry that named no table.
- The OData feed writes its own address into every answer, and took the host
  from `X-Forwarded-Host` as sent. A value that is no host name is now left
  out.
- The PostgreSQL endpoint:
  - **A small query on the catalog could take hundreds of megabytes of the
    server's memory.** Only text was counted against the limit on what such a
    query returns, so 12,000 rows of lists of numbers passed, and a
    connection kept them for as long as it left the result half read. Every
    value counts now, results left open count towards the next, and one left
    unread for two minutes is closed.
  - **Connections that say nothing no longer keep everybody out.** Behind a
    proxy, 100 silent connections filled the endpoint for 15 seconds at a
    time. At most 32 connections wait to sign in; when one more arrives, the
    one that has waited longest is closed.
  - A statement with a long list took time that grew with the square of its
    length to translate: 42 seconds for 28,000 casts, before any time limit
    applied. It takes 3 seconds.
  - A connection keeps at most 512 prepared statements (8 MB of text) and 64
    bound statements (16 MB of parameters). There was no limit.
  - **A PROXY protocol header is read only when the proxy is said to send
    one**, with the new `--pg-proxy-protocol` (`server.postgres.proxy_protocol`).
    It was read from any connection through a trusted proxy, and a proxy that
    sends none passes the client's first bytes on: a client could write its
    own header and choose the address in the audit log and in the rate
    limits. **If your proxy sends the header, turn this on**, or connections
    through it are refused.
  - Limits on catalog queries are counted over all database names a client
    may connect with, and a user or database name at sign-in has at most 128
    bytes.
  - An address that sends 30 cancel requests with a wrong key in a minute is
    not listened to for the rest of it.

### Changed

- **Somebody who may only read is no longer shown what they cannot use.** A
  viewer saw Run, New dashboard, Import, the agent and the pages for data
  sources, jobs, reports, masking and shipping, and got "Permission denied"
  from each. Those buttons and pages are left out for a role without the
  permission, in the command palette and the keyboard shortcuts too, and
  Settings shows a viewer only appearance and hints.

### Fixed

- `EXPLAIN SELECT ...` typed in the Query page failed with a syntax error
  whenever the row cap applied. It gives the plan.

## [0.8.1] - 2026-12-27

### Changed

- **The links at the foot of the simple view's front page stand in groups.**
  Nine links in one row are now three short lists: "Make new", "Share and
  export" and "Setup". A group with nothing in it for the person signed in is
  left out.
- **The top bar of the dashboard editor is one line.** The name is cut with an
  ellipsis when it is long, and what is used now and then sits behind one
  **⋯** button: refresh now, how often the dashboard refreshes by itself,
  filters, settings, share and fullscreen. Who edited the dashboard last is in
  the tooltip of "Saved".
- **The text under an answer is one or two sentences.** The language model
  wrote up to four, which nobody read next to a chart that shows the same
  periods. Texts written before this are replaced the next time one is asked
  for.
- **The Tables page shows the project's tables first**, in the order landing,
  bronze, silver, gold. havn's own tables and the SQL catalog are folded under
  "Show system tables".
- **Suggested questions on the Ask page are made of the project's own
  metrics**, so each of them can be answered.
- **The front page of an empty workspace no longer says accounting.** havn
  reads any system or spreadsheet, and the text says so.
- A dashboard's name on the Dashboards page gets two lines before it is cut,
  and a model name too long for its box in the DAG keeps both ends and loses
  the middle. It used to be squeezed until it could not be read.
- On a phone, a long dashboard name on the simple front page keeps its line
  and the period goes under it.
- A table on the simple front page shows its first three rows and says how
  many there are. It showed only the total, which left an empty box beside a
  taller tile.

### Added

- **`simple_view.showcase`, for showing havn to others.** With it on, the
  sample company and the sample webshop are not offered as sources, and a
  source read from a stand-in server is not marked "Test server". The fact is
  still recorded on the source. Off by default.

### Fixed

- **A connector that had run still read "not yet synced" on the Data Sources
  page.** The page looked its last run up under a name the run log never used.
- **Views showed 0 rows on the Quality page.** A view holds no rows of its
  own, so the column is now empty for it.

## [0.8.0] - 2026-12-26

### Added

- **A PostgreSQL endpoint for Power BI, Tableau and other tools.**
  `havn serve --pg-port 5432` (or `server.postgres` in `project.yml`) answers
  programs that connect to PostgreSQL. A person signs in with their havn user
  name and password and gets what that user may see: masked columns come back
  masked, row policies hide rows, nothing can be written, and each query is
  in the audit log. Queries run through the same layer as the SQL editor.
  Import and DirectQuery in Power BI, live connections and extracts in
  Tableau. Tested with psql, the PostgreSQL JDBC driver and Npgsql.
  A user who is removed, demoted or given a new password loses what an open
  connection had, within a second.
  Connections from other machines must be encrypted: give a certificate with
  `--pg-cert` and `--pg-key`, or let a trusted proxy encrypt with
  `--pg-tls proxy`. See [Power BI, Tableau and Excel](docs/bi-tools.md).
- **An OData feed for Excel** at `/odata/`: the tables and views a person may
  read, with the same masks and row policies. Excel reads it with
  **Get Data > From OData Feed** and nothing to install.
- **"Open in Power BI" and "Open in Tableau".** The simple view has a page for
  using the numbers in Power BI, Excel or Tableau, and a table in the engineer
  view has **Connect a BI tool**. Each hands out a small file that opens the
  tool on the warehouse and asks for the password; the file holds an address
  and never a password. Also `GET /api/bi/connection`, `/api/bi/tables`,
  `/api/bi/powerbi.pbids` and `/api/bi/tableau.tds`. An account locked to the
  simple view may use these and both doors; havn's own tables (`_havn`) are
  closed to such an account in every query, also when its role is admin.

## [0.7.1] - 2026-12-26

### Added

- **Exports in the simple view.** Describe what you want out ("every customer
  with this year's revenue as an Excel file", "a PDF for the board") and the
  language model writes the export. You see what it makes before anything is
  saved or sent: each file with its first rows, and a PDF, picture or web page
  as it looks. Change it in words, save it, run it now or on a schedule, and
  look at or download the files of the last run. The export is an ordinary
  script in `export/` and opens in the engineer view.
- **Preview of an export script.** The editor has **Preview** for a script in
  `export/`: its files with their first rows, PDFs, pictures and web pages as
  they look, and what it printed. Nothing is written, sent or changed: the
  script runs in a process of its own without network, its files go to a
  scratch folder, and what it does to the warehouse is rolled back. Also
  `POST /api/exports/preview`.
- **`out`, `preview` and `havn.files` for export scripts.** `out` is the folder
  `output/<script name>/`, `preview` says whether the run is a preview, and
  `havn.files` has `write_xlsx`, `write_csv` and `write_pdf`, written with the
  standard library alone.
- **`# @havn: isolate=true`** runs a script in a separate process that does not
  have the server's own secrets.
- **The numbers of an answer can be downloaded.** "Download the numbers" under
  the table of an answer in the simple view saves it as a CSV file that Excel
  opens, without a column the reader may not see.
- **The simple view has a way to sign out**, under Settings.
- **A chart built in the engineer view follows the dashboard's period.** The
  widget editor has "Dashboard period": the date column the widget's rows are
  narrowed on. A new widget on a table with one date column gets it by itself.
  The dashboard toolbar has a Period menu, and the simple view's period reaches
  the same widgets.
- **A number can be put together by hand in the simple view.** "Put a number
  together yourself" picks a number the project calculates, a split, a step of
  time and the names to keep, shows the result as you choose, and saves it as an
  ordinary answer. No language model is called.
- **Order and colours by hand on a tile.** Under "Change" on a dashboard in the
  simple view, bars, a pie and a table can be sorted largest first, smallest
  first or by name, and "Appearance" sets a colour per number or name, writes
  the numbers in the chart and makes its text smaller or larger.
- **Text size is a chart setting.** The widget editor's style panel has "Text
  size": small, normal or large. It holds in the engineer view, the simple view
  and on the big screen, and can be asked for in words ("larger text").
- **The widget editor in Norwegian.** Someone who has chosen Norwegian in the
  simple view gets the widget editor in Norwegian. Everyone else sees it as
  before.
- **A new widget gets a title that can be read.** Without a typed title it was
  the table's name as written in the database. It is now "Amount ex vat by
  customer name".
- **"Show as" on an answer.** The chart on an answer's own page can be changed
  to another form its numbers can take, without a language model.

### Fixed

- **Sorting a summed column in the visual widget builder.** A sort on a column
  that was added up, averaged or counted gave a query the database refused.
  It is now sorted by the sum.
- **"Sum by category" and "Top 10" in the widget builder split by a name.** The
  shortcuts took the first text column, which is often an id, and drew a bar per
  row. They now take a column that names things before one that tells rows
  apart, add the amount up, and sort by it.
- **Columns of a chart from the widget builder have readable names in the simple
  view.** `amount_ex_vat_sum` read as it is written. It now reads "Amount ex
  vat", or the name typed for the column in the builder, which is kept when the
  column is summed.
- **A tile per quarter says which months it leaves out.** With the last 12
  months chosen, a tile per quarter starts at the first whole quarter and said
  nothing about the month before it.
- **A tile can have a long name.** The field for a tile's name in the simple
  view stopped at 80 characters; it takes 200, as the server does.
- **Less in the way when changing a dashboard on a phone.** Deleting the
  dashboard, putting it on the front page and the link to the engineer view
  stand under the tiles on a narrow screen, and the bar at the bottom holds
  "Done".
- **A pie that cannot be drawn says so.** Choosing a pie for numbers below zero
  on a tile showed bars with no word about why.
- **A new dashboard stays open while it is filled.** In the simple view, adding
  the first answer to an empty dashboard closed the list of answers to add.
- **Back closes the rows behind a number** in the simple view. It used to leave
  the answer. Going back to a dashboard now lands where the page was left.

- **The period on a dashboard reaches a split with no step of time in it.** A
  tile such as "Revenue per city" showed everything there is, whatever period
  was chosen, and said the period did not reach it. Such a tile is now added up
  over the period, with the change from the period before, when its number has dates.
  What stands at the end of a month, such as what customers owe, is still shown
  as it stands now. In the engineer view such a widget follows the dashboard's
  period and a date filter the same way, and its title bar says which dates it
  is added up over.
- **A tile that goes empty with the period no longer takes the page down.** In
  the simple view, choosing dates with no numbers in them on a dashboard with a
  list or a chart ended in "havn crashed".
- **Nothing scrolls inside the page of a dashboard on a phone.** The row of
  periods moved sideways there, which hid the last of them and let a thumb drag
  the row up and down. It now takes a second line. The ready questions on the
  first page still move sideways, and only sideways.

### Changed

- **A calmer front page in the simple view.** On a phone the period is one
  choice on the same line as the dashboard's name, where there were four
  buttons, a list, two date fields and a button. A tile no longer repeats
  "Checked, updated ..." under every figure: the page says it once, and a tile
  says only what is not as it should be. What a tile says about the period
  stands under its figure. "Edit in the engineer view" is under the tiles, and
  the ready questions are quiet buttons without a line under them.
- **The table list in the widget builder starts with your own tables**, finished
  ones first. havn's own bookkeeping tables are behind a button at the end, and a
  search still finds them.
- **A short list is shown whole.** A tile showed "the 8 largest of 11". A list
  is now cut only when that leaves out at least half as many names as it shows,
  so a tile shows up to twelve and an answer up to fifteen before it is cut.

## [0.7.0] - 2026-12-26

### Added

- **A dashboard opens in both views from either one.** The simple view has "Edit
  in the engineer view" on a dashboard, beside its title on the front page, and
  on every tile while it is being changed, for those who may open that view and
  change the dashboard. The
  engineer view has "Show in simple view" on an open dashboard and in the list.
- **An open dashboard has its own address in the engineer view**,
  `/data/dashboards/<id>`. A reload keeps it open, back and forward work, and
  `?widget=<id>` opens the editor on one widget.
- **A dashboard built in the engineer view can be shown to people who only have
  the simple view.** "Show to people who only have the simple view" in the
  dashboard's settings turns it on. Without it nothing changes for them.
- **The chart type and title of a saved answer can be changed in the widget
  editor** without choosing a table or writing SQL.

### Changed

- **Changing the period on a dashboard in the simple view no longer waits for
  the server.** The browser reads the usual periods ahead and shows a page it
  has read before at once. The server keeps each built page until a row, a
  rule for who sees what, a definition or the reader changes; see
  [How fast the numbers come](docs/simple-view.md#how-fast-the-numbers-come).
  `HAVN_PAGE_CACHE=0` turns it off.
- **The simple view opens sooner.** The sign-in form no longer waits 300 ms
  behind an empty page, the first page's numbers are asked for while its code
  loads, and who is signed in is asked once.
- **The sign-in page and the first page fit a phone screen without scrolling**,
  also with the browser's bars showing. On the front page the question box and
  the first number of the dashboard are on the first screen.
- **An engineer dashboard runs each widget's query once when it opens.** It ran
  them twice.

## [0.6.0] - 2026-12-25

### Added

- **Anyone who logs in to the simple view can change their own password** under Settings. It asks for the
  one they have, and ends their other sessions.
- **Every connector can be used from the simple view**, with a form made for it:
  databases, Shopify, HubSpot, Stripe, Google Sheets, files in S3, and any web
  address that answers with JSON or CSV. A system havn does not know leads to
  uploading a file or giving an address, and no longer to the sample company.
- **Choose tables when connecting a source** in the simple view. Every table says
  what it holds, and what can no longer be answered when it is left out. The
  list can be opened again from the sources page.
- **From the sample company to your own books without losing the answers.** The
  new books are loaded beside the old, every saved answer is tried on them, and
  a list shows what happens to each before anything is changed. The same goes
  for another company in the same system. If it fails, the old books are back.
- **Several sheets of a workbook** can be loaded at once. Sheets with the same
  headers can become one table with the sheet's name in a column.
- **A source that did not load says why** in the simple view, and can be loaded
  at once or given a new login, without being disconnected first.
- **Settings in the simple view**: language for each user, inviting a person with
  a choice of what they may do, and the language model's use this month.
- **The simple view answers in words.** When a number has been calculated, the
  language model writes two to four sentences that answer the question asked:
  "is it going well?" gets a judgement and what it rests on. havn calculates
  every comparison. The model says which figures each sentence rests on, and havn
  holds its numbers, units, months and names against those. Then a second, smaller
  model reads whether the sentence follows from the figures, and looks for causes,
  forecasts and exaggerations. A sentence that fails twice is left out, and a text
  that could not be checked is not shown. This costs one more call for each text, or
  two when something is written again. Figures from hidden
  columns are not sent, and hidden names are sent as stand-ins. This means that
  figures of an answer go to the model, which they did not before. Set
  `ai.wizard.share_results: false` to keep it as it was.
- **The model looks in the data before it plans an answer.** It gets the chart of
  accounts and other small tables whole, and lists of the values that repeat in
  larger ones, so that it no longer guesses which accounts, categories or periods
  exist. When that is not enough it asks for a read-only query or for how a table,
  model or metric is made, and the progress list says what it looks for. Queries run
  as the user, on visible columns, with limits on rows, time and rounds. The
  assumptions name the accounts and categories that were chosen.
  `ai.wizard.share_results: false` turns this off too.
- **A question about one customer's purchases of one thing can be checked.** A
  control may pick its rows by another table with `IN (SELECT ...)`.
- **Meeting reports from a sentence.** Describe the report ("board report on
  profitability for the third quarter"), and the language model suggests the
  period, the title and which numbers go in, in order. You change what you like
  before anything is made. Numbers there is no answer for are built and checked,
  and what the data cannot give is named with the reason.
- **"Write a draft" in a meeting report.** The language model drafts the summary
  and a comment for each number, from the report's own figures, checked in the
  same way. A draft is not part of the report until you use it, and
  never replaces what you wrote. Reports made on a schedule arrive with drafts.
  The figures are calculated without a model as before.
  `ai.wizard.share_results: false` turns the drafts off.
- **A column turned off for the language model is masked in the engineer view.**
  The simple view makes an ordinary masking policy for it, listed on the Masking
  page as "Set in the simple view". It applies in queries, tables, dashboards,
  links, exports, the API and MCP, and follows the column into models. Turning
  the column on removes it. Columns turned off before this get theirs when the
  warehouse is opened. A policy an engineer made is left alone.
- **The sidebar assistant and MCP read masked columns masked for every role**,
  administrators included. `HAVN_MCP_ROLE=admin` opts MCP out.
- **The sidebar assistant can read the data on a server with sign-in**, in
  Review, Auto and Ask: every table, model, metric, lineage and run, as the
  person using it and with their row policies. Before this its commands were
  refused with 401, and in Review they found no warehouse. havn makes a read-only
  credential for each message, which stops working when the answer is finished.
- **On Linux the assistant's shell cannot open the warehouse file**, its copies
  and snapshots or `.env`, and in Review and Ask it cannot write to the project.
  No dependency is needed. What this does not cover, and other systems, is in
  `docs/ask.md`. The project's secrets are no longer in its environment.
- The assistant knows which tab, file or table is open, and names the menu as it
  is.
- **`havn api <address>`** prints what the running server answers on an address,
  as JSON.
- **What the model sees follows column lineage.** A model's column is visible
  when every column it is made of is, so the simple view asks once.
- **Dashboards in the simple view.** Put a saved answer on a dashboard with one
  press, choose how it is shown, move tiles by dragging or with the keyboard,
  and set one period for the page. Every tile says whether its figure is checked
  and how old it is. See `docs/simple-view.md`.
- **"Make a dashboard for me"** makes the dashboard a sentence describes. The
  numbers it needs that do not exist are planned, built and checked as new
  questions, and shown per day, week, month, quarter or year as asked. What the
  data cannot give is named with the reason. There are ready sets too, which
  need no language model.
- **Change a dashboard in your own words**, such as "remove revenue, add wages
  per quarter and show the profit as a line". You see what will be different
  before anything is, and a tile you did not mention stays as it is. A question
  a dashboard suggests is answered on that dashboard.
- **Say how a chart is to look**, in a question, a new dashboard or a change to
  one: "make the costs red", "write the numbers on the bars", "remove the grid
  lines", "draw a line at 500 000 named Goal". You see what will be set first,
  and what a kind of chart has no place for is said. A colour that cannot be
  seen on a light or dark page gets a nearby one there. The simple view, the
  engineer view and reports draw it the same way.
- **"Update the numbers"** on a dashboard loads the sources behind its tiles
  once each, shows how far it has come and names what failed.
- **Change an answer in your own words**, as many times as you like: on the plan,
  on the result and on a saved answer ("Ask more or change it"). The language
  model changes the plan that is there and leaves the rest. A saved answer can be
  replaced, and dashboards and reports follow, or both are kept. The answer you
  have is untouched until the new one has passed its checks and you confirm it.
  What only concerns words, chart or order is not calculated again.
- An answer that is being updated asks only how far the update has come, so the
  page follows it on a slow server too.
- Answers in the simple view can be renamed on their page. `PATCH
  /api/simple/answers/{slug}`.
- **Existing silver and gold models and metrics can be asked about** in the
  simple view, and new answers build on them. A project with only such models can
  ask questions too.
- A text on the simple view's front page that asks for a dashboard goes on to the
  page that makes one. "Make a dashboard for me" is always there for those who
  may build.
- **Show on a big screen** fills the screen with a dashboard's tiles, light or
  dark. The simple view's front page shows the dashboard you choose for it, with
  its period and the widths of its tiles.
- **Dashboard widgets can show a saved answer or a metric** instead of holding a
  copy of its SQL. The widget follows the answer when it changes, and keeps its
  checks. Published pages, embeds, scheduled reports, clone and export work with
  them; an export refers to the answer by name.
- **Spreadsheets as a source** in the simple view: upload an `.xlsx` or CSV file,
  check the first rows and what each column is, and load it. It reads what
  Norwegian Excel writes, with semicolons, decimal commas, `31.12.2026` and
  Windows-1252. A project can have many, and a new file can replace the rows of
  one. No new dependency. Also `havn connect spreadsheet`.
- **Meeting reports in the simple view.** Several saved answers put together
  for a closed month, quarter or year so far, with the change from the period
  before and from last year, a chart, the largest rows, how each figure was
  checked, and your own summary and comments. Preparing a report freezes its
  figures. A prepared report can be printed or saved as a PDF from the browser
  and shared with a link that expires, needs no login and runs no query. A
  schedule can load the sources and put a draft on the front page. See
  `docs/simple-view.md`.
- Jobs take `after:`, which says what havn does when the job has ended. Meeting
  reports use it. See `docs/scheduler.md`.
- **Simple view: numbers from two sources can be checked.** Each part of the
  number is compared with its own source, the parts are put into the formula
  again, a source nothing was checked against is named, and the page says how
  many rows found a partner in the other source.
- **Simple view: a question before two sources are added together.** When a
  number uses amounts from two sources, the user is asked whether one holds the
  same money as the other, such as webshop orders that are also invoiced.
- **Simple view: "why did it change" gets an answer.** The page shows the period
  the question is about, says when the number did not move the way the question
  assumed, and lists what each part of it did to the change. When the data has
  product groups or the like, it names the one that moved the number the most.
- **Simple view: the wizard says what the data lacks.** When the data does not
  hold something the question needs, such as a cost of goods for a gross margin,
  the user is told and can pick something the data can show instead.
- **Simple view: what differs from the question stands at the number**, on the
  result, the saved answer and the first page, together with what the answer
  takes for granted.
- **Six more ready questions in the simple view**: gross profit and margin per
  month, bank balance and how long it lasts, overdue per customer, the costs
  that grow the most, gross profit per product group, and days paid late per
  customer. Each needs no language model and is offered only when the connected
  sources have the data for it.
- **Charts in the simple view show what was asked.** Several numbers stand
  beside each other, a percentage gets a chart of its own under the amount, a
  number per name over time is stacked, side by side or one line each, and
  shares are a pie or shares over time. More names than colours are added
  together as "Other". Answers, dashboard tiles and meeting reports draw them
  the same way.
- **Any period on a simple view dashboard**: a year, a quarter, a month or two
  dates of your own, beside the usual ones. The number of rows on a tile can be
  chosen.
- **Sample webshop connector** (`demo_webshop`): the orders behind two thirds of
  the sample company's invoices, with products, discounts and unit costs. It can
  be connected next to the sample company, and one ready question reads both.
- **Ask is metered.** The tokens of `havn ask`, the Ask page and the `ask` MCP
  tool are recorded, and `havn ai usage` shows them beside the simple view's,
  in a new `used_by` column (last in the CSV). `ai.ask_monthly_token_cap` sets
  a monthly limit for Ask; there is none unless you set it.
- **A setup code for the first account.** On a server started with `--auth`, the
  first visitor becomes the admin. With `HAVN_SETUP_CODE` set, that also takes
  the code; with `HAVN_SETUP=off`, it is refused altogether. Neither is on
  unless you set it.
- **`havn users create` takes the password from standard input**
  (`--password-stdin`) and sets attributes (`--attribute key=value`).
- **`/api/health` says whether the workspace is healthy.** New fields count the
  schedules and those that are failing, and say whether the scheduler runs and
  the disk is nearly full; `status` is unchanged. `/api/health/details` names
  them for users who are signed in.
- **`havn serve --trusted-proxy ADDRESS`** (or `server.trusted_proxies` in
  `project.yml`) for a reverse proxy on another host or in another container,
  where every user shared the proxy's address in rate limits and the audit log.
  Without it, only a proxy on the same machine is believed, as before.
- **Signing in is in Norwegian on a server whose default view is the simple view
  in Norwegian**, and creating the first account there leads to the simple view.
- **Disconnect a source** from the simple view's sources page. The confirm step
  names the answers that go with it. Data, login, script, jobs and the models
  the wizard made are removed; anything made or changed in the engineer view
  stays.
- **Which company a Tripletex login is for** is shown on the last step and the
  sources page. Connecting again with a login for another company asks first,
  and an accounting office picks which client to load. The connector takes a
  `company_id` for this. Not yet run against a real account.
- **Tables loaded outside the simple view** are listed on its sources page with
  the choice of what the language model may see. Their columns used to stay
  hidden from the model without anyone being told. The question page says when a
  table has undecided columns.
- **`HAVN_TRIPLETEX_URL`** points the Tripletex connector at a stand-in server,
  for demonstrations without an account. Only the environment `havn serve` was
  started with can set it, and the simple view says that the data is from a test
  server.

### Changed

- **Charts in the simple view show what was asked for.** "As a table" puts the
  table where the chart was. "Top 3 and bottom 3" shows both ends. A list loses no
  single name, and a week is never cut in two. "In the same chart" draws an
  amount and a count together, with an axis on the right in the line's colour.
  The large figure above a list says what it is of. "Sorted by city" is sorted by
  city, and "1 Monday" is written "Monday". When a pie or stacked shares cannot be
  drawn, the proposal says why.
- **A dashboard described in words opens with the period it is about**, and the
  quarter that is running is in the chart, marked as not finished. It used to be
  left out of the last 12 months. A tile that does not follow the period says so
  above its figure.
- **The engineer view works on a phone.** The bottom bar has "More", with the
  simple view, the files, the agent, Settings and Logout, and the simple view
  also has a button at the top. Pages stack in one column, wide tables scroll
  in their own box, and the model graph follows one or two fingers.
- **The welcome tour opens by itself only in an empty workspace** that has the
  simple view off. It names the pages as the menu does now, and Settings still
  has it.
- **A question that cannot be worked out ends in choices, not in an error.** The
  simple view offers questions close to the one asked, another attempt, or your
  own words. A failed plan gets two repairs instead of one
  (`ai.wizard.max_repair_rounds`), and check names in English are no longer shown.
- The simple view asks how often numbers should be updated only when the source
  has no schedule. A new answer follows the one there is, and never changes it
  without being asked.
- **The simple view uses Claude Code unless `project.yml` names another
  provider.** An `ANTHROPIC_API_KEY` in the environment no longer moves it to the
  API, and Claude Code is started without the key, also by `havn ask`, so the
  sign-in on the server is what is used. Name `provider: anthropic` to use a key.
  When Claude Code is missing or not signed in, the simple view says that and
  does not try another vendor's tool.
- **One set of charts everywhere.** Dashboards, published pages, Ask, the query
  page and the simple view draw charts the same way: one value axis, readable
  dates, the same eight colours in the same order, and exact numbers with the
  pointer or the arrow keys. Saved dashboards open as before and take the new
  look. A combo chart whose numbers differ much in size gets two panels instead
  of two axes. See `docs/dashboards-sharing.md`.
- The widget editor's preview is the widget itself, with all its settings, and
  an opened widget keeps its chart type. "Log scale" and "Label rotation" are
  gone: they never did anything.
- **The simple view is light and calmer.** The front page starts with the
  question, answers and forms are white panels in one centred column, the passed
  checks are one line that opens, and account ranges and table names are shown
  only on request. A failed or missing check and every caveat still stand in the
  open. Light or dark is chosen on the front page, apart from the engineer
  view's theme. The sign-in page follows when the simple view is the default.
- The first page of the simple view says what havn does and offers to connect a
  data source, near the top, before there is any data. Of the work left half
  done it shows the newest piece and folds the rest.
- The metadata schema is at version 5, with tables for the meeting reports and
  two new columns on dashboard widgets, `source` and `source_ref`. The upgrade
  runs the first time havn opens the warehouse for writing. Saved widgets are
  unchanged.
- **Simple view: shares and margins are checked row by row.** They used to
  carry the warning "not checked row by row".
- **Simple view: the second number of a ready question is checked too.** The margin
  in percent, the growth in percent, the days overdue and the months the money
  lasts are recomputed from the source, in all and row by row. They were always
  marked "not checked".
- Simple view: a ready question is used before a new calculation when it has the
  number asked for, and "overdue" is counted to the latest date in the data and
  not to today's date.
- **Simple view: an impossible number is refused**, such as a negative number of
  days. When only a few rows are outside what is possible, the answer is shown
  with a warning that names them.
- **Simple view: a number with a part that is zero over all the data is not
  shown as an answer**, and neither is one that is more than a quarter off a
  control total.
- **The sample company has complete books.** Its ledger had sales, salary and
  rent; it now also has stock, suppliers, payroll tax, VAT, running costs, a bank
  account and opening balances on 28 accounts, and invoices have the day they
  were paid. Customers, invoices and revenue are unchanged. Connect the sample
  company again to get them: a file 0.5.0 wrote is updated, and one that someone
  has edited is left alone.
- The front page of the simple view names the check against the source even when
  the answer has a second number without a check of its own. The list of checks
  still says so.
- On a narrow screen the number that opens its rows stays in view, not the last
  column.
- `havn serve` warns when it listens on an address others can reach without
  sign-in, as the Docker image does by default. The Docker examples now use
  `--auth`, and `HAVN_AUTH=1` and `HAVN_SCHEDULE=1` in the environment turn
  sign-in and the scheduler on without changing the command.
- **Scheduled reports follow `scheduler:` in `project.yml`.** With
  `scheduler.timezone` set, a report's schedule is now read in that zone, as
  streams and jobs already were; it used to be read in the server's local time,
  which is still what applies without the setting.
- **One set of documentation.** The wiki in the web UI and the website now show
  the same pages. Where the two said different things, or either was out of
  date, the page now says what havn does. The website
  gains the pages that only the wiki had, and the wiki those that only the
  website had. All addresses are as before. The CLI and API references list
  every command and every endpoint. Settings that havn accepts but does not use
  are described as such.

### Fixed

- **This year is compared with the same months of last year.** An answer per year or
  quarter that asked why a number had changed held a year that was not over against
  the whole of the one before, on the page, in the list of what changed it and in
  the text. Both are now cut to the months the data covers in both, and the page
  says which. Where that cannot be done nothing is compared. Saved answers are right
  from the next time they are opened, and their texts are written again when you ask
  for it.
- **An overdue amount is dated to the day it was measured to,** the latest invoice
  date in the data, in a report's heading, in its drafts and on the answer's page.
  A report dated it to the day the data was loaded.
- **"Who buys less than before" shows the amount before and the amount now,** and a
  question about a budget shows the amount reached and the budget. A customer who has
  stopped is then told from one who buys a little less. This applies to new answers.
- **What customers owe at the end of each month is no longer added up** in a report or a
  dashboard tile for a quarter or a year, nor in the text about it. The last month in the
  period is the number. This applies to new answers; make an older one again to get it.
- **A number for a part of the company says so in the text,** as "in the web shop"
  for a margin made from its order lines. This applies to new answers.
- **A draft in a report is outdated when any figure it was written from changes,**
  and not only those the page shows.
- **Two series in a chart no longer get the same colour** when one of them was
  given a colour. One colour asked for a split chart gives shades of it instead of
  nothing, a colour finds "last year" also when the answer calls it "the year
  before", and a colour that could not be used is always said. This also goes for
  charts in e-mails.
- The table on a phone no longer covers its columns when there is nothing to open
  in it, and says that it goes on to the side.
- What changed a number is one table when its groups and its parts are the same.
- Two questions asked at the same moment right after havn has started both work.
- **A ready question no longer stops working because something else has its name.**
  A metric or model name that is taken is replaced by a free one, for ready questions
  and for answers built at the same moment. If a ready question still cannot be used, a
  plan is written for it. An answer nobody confirmed is not used in other answers, and
  is removed after 14 days.
- **What a dashboard is missing can be tried again** from the last step.
- **Periods the data only partly covers are named** on every tile and answer page, and
  nothing is compared with them. A year-before column is empty where the data has no
  whole period a year earlier.
- **A saved answer is used on a new dashboard only when its unit, period, length of time
  and language are those asked for.**
- **The question about counting the same money twice** is asked only when amounts from two
  sources are added together or one is shown as a share of the other.
- **Pay is suggested hidden from the language model**, and so are absence and health in
  tables with an employee.
- **"Connect a data source" is on the sources page**, and the sample sources stand last
  once something is connected.
- **Starting several sessions at once right after a restart** no longer fails with
  "Unknown wizard kind".
- **On a phone the page no longer zooms in or slides sideways** when a field is
  tapped or two fingers are used.
- **Simple view: every number in an answer is checked, not only the first.** An answer with
  several measures checks each of them against its source and against the rows behind it. A tile
  says "partly checked" when one of its numbers was not, and a measure that is 0 in all the data
  says so.
- **Logging in twice at the same moment no longer fails** with an internal error for one of the two.
- **A REST API key no longer follows a redirect to another host.** The connector, the scripts it writes and
  API polling sent it along. Connections made earlier need `havn connectors regenerate NAME`.
  Polling also sends the key in the header the connection names.
- Engineer view: a dashboard made in the simple view shows its figures there. Its widgets said
  "Not configured". Editing or duplicating one keeps the answer it shows, and a report's condition can use it.
  All series are drawn, not the first four, and a percentage beside an amount has an axis of its own.
- **Suggested column choices can be saved as they stand.** The page where you
  choose what the language model may see kept its button off until something was
  changed, so a table loaded outside the simple view could not be given the
  suggested choices. It now says that they are a suggestion and offers "Use these
  choices". Until then the columns stay hidden, as before.
- **Simple view: a question about an older period got the newest number.** Only
  the 24 latest periods were read, and nothing said so. All of them are now
  drawn, and a period without numbers is named.
- **Simple view: a month without a number was left out of an answer's chart**, so
  the months on each side stood next to each other. It is now a gap there too.
- **Show on a big screen** cut off charts under a long note. A wide tile now has
  its chart beside the figure.
- **Simple view: lowest first was drawn largest first**, and the sentence named
  the largest. Answers keep their own order.
- **Simple view: a dashboard tile dropped every number but the first** of an
  answer with several.
- **Simple view: a ready question is not offered when it cannot be saved.** The
  front page showed it even when an earlier answer had taken its file name, and
  building it always failed.
- **Simple view: a suggested dashboard says "new" for answers it will make.** It
  said they were being made before anyone had pressed the button.
- **`governance:` in `project.yml` was ignored.** `python: refuse`,
  `isolation: strict` and `pii_schemas` had no effect, so users that masking or
  row policies apply to could always run Python. A project that has the section
  now gets what it says; a value that does not exist is an error.
- **`streaming:` in `project.yml` was ignored.** It now sets how often webhook
  events reach `landing`, how many at a time, and when a DuckLake warehouse is
  tidied. See `docs/streaming.md`.
- **`GET /api/connectors` returned secrets in clear text** to everyone who may
  read the project: only keys with one of five names were hidden, so the access
  token of Shopify and Databricks, the Tripletex tokens, the BigQuery key, the
  AWS keys and the `Authorization` header of a REST API were not. Every
  parameter a connector calls secret is now hidden, and so are other keys that
  look like one and logins inside addresses.
- **Warehouse data under `.havn/` could be committed to git.** The `.gitignore`
  from `havn init` did not cover Pipeline Rewind's copies of the tables
  (`.havn/snapshots/`), `.havn/metadata/` or the check results of the simple
  view. It does now, and `havn serve` adds what an existing project lacks to
  `.havn/.gitignore`. Your own `.gitignore` is not changed. If
  `git ls-files .havn/snapshots` lists files, they are already in the history.
- **`policies.deny` with a table in front of the column did nothing.** An entry
  such as `silver.customers.national_id` now forbids that column. `havn validate`
  warns about an entry that matches nothing, `forbid_in_schemas: gold` works
  like `[gold]`, and `* EXCLUDE (national_id)` no longer counts as using it.
  `POST /api/check` reports a model that breaks a rule, as `havn check` does.
- **Pipeline Rewind could restore the wrong rows.** Whether a build had the same
  data as before was judged by the first column of a table, and by the number of
  rows alone for a view, so a build that changed anything else was recorded with
  the older data. All of the data is compared now. A run that an earlier version
  recorded as unchanged is refused, with the run whose data the file holds.
- **Whole-number totals came back as decimals.** A `HUGEINT` column, which is
  what `SUM` of whole numbers gives, came out as a rounded `DOUBLE` of Rewind,
  `havn version restore`, the rollback of a failed deploy and `havn migrate`. It keeps
  its type and every digit, and so do enums, intervals and the like.
- A model that is a view can be restored in Rewind. It failed with an error.
- **A contract with `severity: warn` failed the command.** `havn contracts` and
  `havn check` exited with 1 for it. They now print a warning and exit with 0,
  unless `escalate_after` has made it an error. `havn check` did the same for an
  `@assert` with `severity=warn`, which is now a warning too.
- The **Scheduler** section in the web UI's settings was always empty. It lists
  the streams that have a schedule, with when each last ran on it and how that
  went.
- A `.dpnb` file made with **+** on a folder in the file list was empty and did
  not open as a notebook.
- **Simple view:** the sentence under a figure also gives the answer's second number,
  so a question about the margin is answered in percent and not only in kroner.
- **Simple view:** an answer to a question about one month shows that month first,
  and not the newest one.
- **Simple view:** a budget or forecast is no longer asked about as if it could be
  the same money as the sales, and an uploaded file goes by the name you gave it.
- **A misspelled setting value in `@config` or `@model` was built anyway.** An
  unknown `incremental_strategy`, such as `mrege`, loaded the model with the
  default strategy, and an unknown `on_schema_change` counted as the default. An unknown
  `materialized`, `incremental_strategy`, `on_schema_change`, `strategy`,
  `hard_deletes` or `batch_size` now fails `havn validate` and the build of that
  model, also when the setting has no effect on it or the model was built
  before. The message names the allowed values and the closest one.
- **`alerts.on_assertion_failure` did nothing.** When an assertion rejects a
  model in `havn transform`, a stream or a job, an alert now names the model and
  the assertion. It is on unless you set it to `false`, whatever `on_failure`
  is, and comes besides the alert that the run failed. Assertions with severity `warn` send none.
- **The metric `havn_warehouse_size_bytes` was always 0.** It is now measured at
  each scrape: the file of a DuckDB warehouse, the Parquet files of a DuckLake
  one.
- **Webhook events were never deleted from `_havn.webhook_staging`** after they
  had been moved to `landing`, so the table kept growing. They now go about an
  hour after they arrived. An event that has not been moved is never deleted.
- **A model that `policies.deny` refuses was built all the same** by
  `POST /api/transform`, by a Rewind restore that rebuilds what is downstream, by
  the live runner, and in the scratch check of a change set. It is now refused
  there too. `havn transform` ends with exit code 1 and sends the failure alert
  when a model is refused; it ended as a success.
- **Webhook events that were waiting when the server stopped** were not moved to
  `landing` until the next event arrived. They are now moved after a restart.
- **Editor: Ctrl+S right after typing saves the last characters too.** Within a
  few milliseconds of the last keystroke the file was written without them.
- Hints no longer cover the buttons of a page they are not about, or the tabs
  above the one they are about, and no longer keep the page rendering while they
  are shown. The hints about the DAG and the Alt+number keys say what these do.
- Table cells coloured by a rule have text that can be read in every theme.
- Agent sidebar: code inside bold and in table cells is shown as code, and a
  long command wraps instead of running off the edge.
- The first page of the tour no longer says that data never leaves your network:
  it can, when you choose a hosted model or run havn on a server.
- A user with the attribute `simple_only` got 403 on public dashboard links that
  open for anyone who is not signed in. A dashboard link that needs an account
  still refuses them.
- **Simple view: the answer to "What do you mean?" reaches the calculation.** The
  choice was used to pick a way forward and then forgotten, so the plan could
  use another definition.
- Simple view: a plan may have five controls, as its rules say. Four was the limit.
- Simple view: a question keeps its subject when the wizard asks back. "How long
  does our money last?" could turn into a question about customer payments.
- Simple view: every number in a column has the same number of decimals.
- Simple view: one row is no longer "1 rows", and negative numbers in the checks
  use the minus sign.
- **A scheduled report was dropped when its minute passed unseen**, because
  another run held the scheduler or the server was down. It is now sent when
  the scheduler gets to it, `scheduler.catchup` covers reports, and every fire
  is in `havn schedule --history`. `havn schedule` also starts when reports are
  the only thing scheduled.

- **`havn serve` stopped with SIGTERM** (systemd, `docker stop`, `kill`) left
  `.havn/serve.json` behind, so other commands still looked for the server, and
  cut a scheduled run off. It now cleans up and gives the run its 30 seconds,
  as Ctrl+C did. A second SIGTERM ends it at once.
- **A `simple_only` user could still join a shared editing session** when they
  knew its id. The connection is now refused, and closed if the lock is set
  while it is open.
- **Values typed in a connector form could become code** in the script havn
  writes for it, for every connector that takes an address, a database name or
  the like. They are now always data. A quote in a password or a path no longer
  breaks the script either, nor does a space in a Google sheet's name, and a
  Shopify token is sent only to a `myshopify.com` address. Run
  `havn connectors regenerate NAME` to write an existing script again.
- **A scheduled run could fail without an alert** when it never got started, for
  example because its models form a cycle or the warehouse was locked, and a
  scheduled report always did. Both now send `alerts.on_failure`. The scheduler
  says at start when no alerts are set up.
- **Report names refused æ, ø and å**, and every other letter outside English.
  A subject with a line break no longer stops the mail.
- **`havn backup` beside a running server lost data.** The command could not
  open the warehouse, copied the file without its write-ahead log and called
  the result verified. The running server now takes the backup (set
  `HAVN_TOKEN` if it runs with `--auth`), and when no consistent backup can be
  made the command says so and exits 1. A backup records the row count of every
  table; `havn backup-verify` and `havn backup-restore` compare with it.
  Existing backups still verify and restore.
- **A backup through the server's API released DuckDB's file lock** on Linux
  and macOS, after which another process could open the warehouse for writing.
- **`havn backup-restore` replaced the warehouse under a running server.** It
  now refuses while another process has the file open.
- **An answer the simple view could not read was metered as free.** When the
  language model had answered but its answer was cut off or did not parse, no
  output tokens were recorded. The tokens the provider reports are now counted,
  also toward `ai.wizard.monthly_token_cap`.
- After trying the sample company, Tripletex could not be connected in the same
  workspace, and the wizard said so only after it had loaded the books. It now
  says so before it asks for a token, and offers to remove the sample company
  first.
- "Go back" on the login step of a source asked for the login first.
- Columns that hold a STRUCT, LIST, MAP or JSON value were suggested visible to
  the language model even when a field inside them held personal data. They are
  suggested hidden. Text columns named for a person's role, such as `selger` or
  `kontaktperson`, are too.

### Security

- **The simple view's language model could get a hidden value** through the queries described
  under 0.5.1, through the number of rows a hidden number made, by joining a hidden column with a visible one, or through a `UNION BY
  NAME`, a whole row as one value or the values of an ENUM type. None of these are sent now.
- Everything under 0.5.1 below is also in this version.

## [0.5.1] - 2026-12-25

### Security

- **Masked values could be read with some queries.** A masking policy covered the usual ways to name a
  column, but not all the ways DuckDB has. A viewer or an editor could get the real values of a masked
  column, use it in a filter, and see it in a table or view built with such a query. Masking is now
  done where the table is read, so the rest of the query only has the masked values, whatever it says.
  Lineage reads such queries too, and what it cannot follow is refused to those the policy applies to. Upgrade
  if you use masking. Models are checked again after the upgrade without a new build, except where the
  file was changed after the last build: those are refused to the same people until they are built.
- **Row policies did not follow the data into some tables**: those built from an ephemeral model, and those a
  Python model made from a table it named in another way than with `ref` or a plain SQL text. The
  largest and smallest value of a column could also come from rows that are kept from the reader.
- A table built from one whose lineage could not be traced is refused to those a mask applies to, as the
  first one is. This includes a Python model that names a masked table in its code. `@declassify *` in a SQL
  model opens that model, also when it reads such a table.
- The values an ENUM type lists are no longer shown to those who see the column masked.
- The report on a change set left masked values in its sample rows when the change gave them another
  column. Those rows are now left out for people the policy applies to.

What is different for those who see a column masked: an empty value stays empty and does not become `***`,
`rowid` cannot be used on the table, and `GROUP BY` on a column masked with `hash` takes longer on large tables.

## [0.5.0] - 2026-12-22

### Added

- **Simple view**, a second front end at `/simple` for people who do not write
  SQL. It connects a source, asks what they want to know, and shows a number
  that has been checked against the rows behind it and against a control total.
  The models, metric and job it writes are ordinary project files. Off by
  default; turn it on with `simple_view.enabled` in `project.yml`. See
  `docs/simple-view.md`.
- **`havn registry`** lists, shows, approves and rejects the questions the
  simple view has learned. An approved question is offered to every workspace
  that shares the registry, and needs no language model.
- **Column visibility for the language model.** In the simple view the model
  sees values only from columns someone has marked visible; every other column
  is hidden, including ones added to a source later. Each call is recorded in
  `_havn.ai_calls`.
- **`simple_only`**, a user attribute that keeps an account in the simple view:
  the server refuses it everywhere else.
- **`havn ai usage`** prints tokens per day and model for the simple view.
- **Tripletex connector** (`tripletex`): customers, invoices, the chart of
  accounts and the general ledger, with the API token a company creates in
  Tripletex or with a consumer and an employee token. Built from Tripletex's API
  document and not yet run against a real account.
- **Sample company connector** (`demo_accounting`): invented invoices and ledger
  postings for a Norwegian company, for trying havn without data of your own.

### Changed

- The first time 0.5.0 opens a warehouse for writing it adds two tables to
  `_havn`, `ai_column_visibility` and `ai_calls`. Both stay empty unless the
  simple view is used.

## [0.4.1] - 2026-12-11

### Changed

- **The web UI serves its own fonts.** It used to load eleven font families
  from Google Fonts, so every visit to the UI or to a published dashboard
  contacted Google, and an install without internet access looked different.
  The fonts now ship in the build (about 690 KB). `docs/limitations.md` lists
  what the UI still loads from elsewhere: the `/docs` and `/redoc` API pages.
- **`havn validate` runs the same `@config` checks as `havn check`.** A
  misspelled key or an unknown materialization used to pass with "Validation
  passed". Both commands also warn when a table or view sets
  `incremental_strategy`, `incremental_filter`, `partition_by` or `watermark`,
  which only an incremental model reads.
- **`havn history` hides skipped rows** and says how many; `--all` shows them.
  `havn status` and `havn context` report the last run that did something.
- **Exit codes.** `havn diff`, `lineage`, `impact`, `explain`, `perf`,
  `freshness` and `sentinel` exit 1 when the model or column they were given
  does not exist, and `havn run` and `havn transform` exit 1 when a selector
  or script matches nothing. A `state:` selector that finds nothing changed
  still exits 0.
- `havn init` refuses a project name that is not a usable directory name. A
  path still works, and the project is named after its last component.
- `havn macros` shows the first line of each docstring; `havn macros NAME`
  prints the rest. `havn jobs list` lists jobs, as bare `havn jobs` does.
- Buttons and menu items in the web UI use sentence case.
- The server no longer keeps a separate read pool. DuckDB never allowed
  read-only connections beside the write connection in one process, so reads
  already went through the shared connection; the `havn_read_pool_idle`
  metric, which was always 0, is gone.

### Fixed

- **A project from `havn init` taught config that does nothing.** The sample
  events model set `incremental_strategy` and `unique_key` on a table, and the
  generated `CLAUDE.md`, `.cursorrules` and Copilot instructions showed that
  line as the incremental example. The sample is a plain table with
  `-- havn:primary_key = event_id`, so `havn diff` reports changed rows as
  modified, and the instruction files show a real incremental model.
- **Panels that failed to load looked empty.** Quality, Tables, Sources, Wiki,
  the DAG, History, Governance and others showed "no data" or a spinner when
  their request failed. They now say what could not be loaded and offer a
  retry.
- **Text on accent, green and red buttons was unreadable in several themes**
  (white on the default theme's accent was about 1.9:1). Every theme now
  defines the text colour for those fills at 4.5:1 or better.
- Buttons and inputs use the theme font instead of the browser default.
- Styles that read variables no theme defined (the retry button background,
  the diff panel's expanded row, the query plan tints) are fixed.
- Web UI keyboard and screen reader access: icon-only buttons have names, the
  cron wizard and DAG target picker trap focus and close on Escape, file
  links in the output panel and agent sidebar work from the keyboard, and
  rewind runs are buttons with arrow-key movement.
- **A broken `project.yml` printed a traceback.** A section of the wrong type,
  an unknown `--env`, or `--env` in a project without environments now gives
  one line naming the problem.
- `havn backup-restore` verifies the backup before it says it will overwrite
  the warehouse.
- `havn serve` could abort at exit on Linux ("terminate called without an
  active exception") after a connection reset. The background checkpoint is
  stopped before a reset, and the warehouse connection is closed at shutdown
  when nothing is using it.
- `havn live status` could show a refresh's data with the previous refresh
  count.
- CLI tables keep model names whole in an 80-column terminal (`history`,
  `diff`, `test`, `live status`, `macros`).
- `havn rewind` prints run ids that `rewind snapshot` accepts; its help, and
  the help of `sentinel` and `mask`, list the actions and methods that exist.
- `havn jobs run` reports a job file that is not valid YAML as that, names the
  available jobs when the name is unknown, and prints why a step failed when
  it never got to run.
- `havn context` no longer drops text in square brackets from its output.
- `havn ls` and `havn transform` suggest close model names for a selector
  that matched nothing.
- Docs corrected against the code: the CLI reference, pipelines, transforms
  (`@depends_on` adds to the extracted dependencies), versioning, notebooks,
  quality, masking, connectors and limitations.

## [0.4.0] - 2026-11-28

### Security

- **On DuckDB 2, the read-only query check let writes through.** DuckDB 2
  accepts `INSERT`, `UPDATE`, `DELETE` and `COPY` inside a `WITH` clause
  (`WITH d AS (UPDATE ... RETURNING *) SELECT * FROM d`), and havn judged such
  a statement by its final `SELECT`. Any signed-in user who could run a query,
  viewers included, could change or delete warehouse data through
  `/api/query`, dashboards, the MCP server and the other read-only surfaces,
  including havn's own `_havn.users` table, so a viewer could make itself an
  admin. `COPY` in a `WITH` clause wrote warehouse data to a file on the
  server, also from connections opened read-only. Governed Python and
  `/v1/sql` let a non-admin write to `_havn` the same way. This affects every
  havn release up to and including 0.3.1 running on DuckDB 2.x: releases
  before 0.3.1 set no upper bound on DuckDB, so a fresh install on Python
  3.11 or newer, and the Docker image (Python 3.12), got DuckDB 2. DuckDB 1.x
  rejects these statements, so installs on DuckDB 1.x were not affected.
  Upgrading fixes it: a write anywhere inside a statement (a CTE, a subquery,
  a nested `WITH`, `EXPLAIN ANALYZE`) is refused, judged both from the text
  and from DuckDB's own parse tree, and read-only queries now run in a
  read-only transaction as well. If you ran an affected version with sign-in
  enabled, check user roles (`havn users list`) and the audit log for queries
  that put a write inside `WITH`.
- **The read-only query check allowed DuckDB functions that read files or
  change the database's settings.** It refused a fixed list of dangerous
  functions and let everything else through, and DuckDB has more of them
  than the list named. In every havn release up to and including 0.3.1, on
  DuckDB 1.5 as well as 2.x, a signed-in user with read permission could,
  through `/api/query`, dashboards, the MCP server and the other read-only
  surfaces: read the Parquet metadata (schema, row groups, statistics) of any
  Parquet file the server can read, also outside the project
  (`parquet_full_metadata`); make DuckDB write log files into a directory of
  their choosing and change its logging settings for everyone
  (`enable_logging`, `disable_logging`, `truncate_duckdb_logs`); and force a
  checkpoint (`checkpoint()`). On DuckDB 2.x they could also read the
  contents of any CSV, JSON or Parquet file the server can read
  (`read_single_csv_file` and friends) and write a profiling file to any path
  (`enable_profiling`). Upgrading fixes it: table functions are now allowed
  from a fixed list (generators such as `range` and `unnest`, `json_each`,
  the catalog listings, and your project's table macros whose body passes the
  same check), every function DuckDB ships is classified, and functions with
  side effects (`nextval`, `setseed`, `write_log`, ...) are refused. Reading
  DuckDB's settings (`duckdb_settings()`, `current_setting()`), attached
  database paths and the layout of havn's `_havn` tables through
  `pragma_show` / `pragma_table_info` is now admin-only, and DuckDB secrets
  and logs cannot be read through queries at all. `EXPLAIN ANALYZE` from the
  query panel, the CSV export and collaboration sessions now run in the same
  read-only transaction as a query.
- **A query could make the server download and load DuckDB extensions.**
  DuckDB installs a known extension the first time a query names one of its
  functions or types, so `SELECT '127.0.0.1'::INET`, `stem(...)` or
  `excel_text(...)` from any signed-in user with read permission downloaded
  the inet, fts or excel extension from the internet, wrote it to the
  server's disk and loaded it into the server process. This affects every
  havn release up to and including 0.3.1, on DuckDB 1.5 and 2.x. On DuckDB
  2.x, `SHOW <setting>` also returned DuckDB settings to such a user,
  including S3 credentials set with `SET s3_secret_access_key`. Upgrading
  fixes both: read-only queries can only use functions and types that are
  already loaded, and `SHOW <setting>` is admin-only. If your server should
  never fetch extensions, also set DuckDB's `autoinstall_known_extensions`
  to false for it; havn leaves that setting alone, because its connectors
  rely on extensions loading on first use.

### Added

- **The scheduler keeps a history.** Every fire of a scheduled stream or job
  is recorded in `_havn.schedule_history`: when it was due, when it started
  and finished, how late it started, and whether it succeeded, failed, was
  skipped or was missed. `havn schedule --history` shows it, and so does
  `GET /api/scheduler/history`. Rows are kept for 30 days
  (`scheduler.history_days`). A fire that comes due while another process
  holds the warehouse is still recorded, with its outcome, once the
  warehouse can be opened again.
- **Overlap rules.** There is now a defined rule for a stream or job that is
  still running, or already waiting, at its next fire time. `overlap: skip`
  (the default) records the fire as skipped; `overlap: queue` lets one run
  wait and start when the current one finishes.
  Set it under `scheduler:` in project.yml, on a stream, or in a job file.
- **Missed fires after a restart.** When the scheduler starts, fires that
  passed while it was down are recorded as missed. With `catchup: true` the
  newest of them runs once; by default they are only recorded. A fire the
  history already holds is never run again, also when the scheduler restarts
  in the same minute.
- **Time zones for schedules.** `scheduler.timezone` (an IANA name such as
  `Europe/Oslo`), or `timezone:` on a stream or job, sets the zone cron
  expressions are evaluated in. Without it the server's local time is used,
  as before. A fire time skipped by a daylight saving change runs at the end
  of the gap, and one that occurs twice runs once. An unknown zone name stops
  `havn validate` and the scheduler with an error instead of falling back to
  local time. `havn schedule` shows each schedule's next run in its zone.
  havn now depends on `tzdata`, so zone names also work on Windows.
- **`havn schedule --env`.** The scheduler builds the environment's
  warehouse, chosen the way `havn stream --env` chooses it (default: the
  active environment). Under `havn serve --schedule` scheduled runs build the
  warehouse the web UI shows: the server's `--env`, the environment switched
  to in the UI, and the checked-out branch's warehouse.
- **One scheduler per warehouse.** A second scheduler on the same warehouse
  (`havn schedule` while `havn serve --schedule` runs, or two `havn
  schedule`s) refuses to start and names the process that holds it. The lock
  is the operating system's, so it goes away with its process, also after a
  crash. Two environments of one project can each have their own scheduler.

### Changed

- **havn upgrades its own metadata tables in a controlled way.** The `_havn`
  schema now has a version, recorded in `_havn.schema_migrations`. The first
  time a new release opens your warehouse for writing, it applies the pending
  migrations, each in its own transaction. A failed upgrade is rolled back and
  stops with an error that names the step, instead of being skipped silently
  and breaking something later. Warehouses created by any 0.2.x or 0.3.x
  release are brought to the same schema, with their rows kept. Read-only
  commands never change the schema. `havn status` shows the version and any
  pending migrations, and an older havn opening a warehouse that a newer one
  has upgraded warns instead of guessing. Taking a backup (`havn backup`)
  before upgrading is still wise. See docs/upgrading.md.
- **The scheduler no longer stops ticking during a run.** Due runs are
  handed to worker threads while the scheduler goes on checking schedules,
  so lateness, skips and missed fires are recorded on time. Runs still
  execute one at a time by default (`scheduler.max_concurrent: 1`): two runs
  writing the same warehouse at once can fail on DuckDB write-write
  conflicts, so running several at a time is opt-in and only safe for
  streams and jobs that write different tables (creating the same schemas
  and havn's own tables at the same moment is safe). A change to
  `max_concurrent` in project.yml takes effect without a restart.
- **Stopping the scheduler is predictable.** Ctrl+C on `havn schedule` (or
  stopping `havn serve --schedule`) cancels runs that have not started and
  gives running ones 30 seconds to finish; a second Ctrl+C quits at once.
  A run cut off this way is marked `interrupted` in the history.
- **A stream runs the same way from the terminal, the scheduler and the web
  UI.** All three now go through one pipeline engine, so a stream behaves
  identically wherever it is started:
  - Steps run in the order they are listed in project.yml. Streams started
    from the web UI used to merge all steps into one graph, so a step could
    start before the one listed above it had finished.
  - The scripts and seeds of one step run one at a time, in name order, and a
    failed ingest script stops the rest of its step. The web UI used to run
    them side by side.
  - Models inside a transform step build in parallel as soon as their own
    upstream models are done, also for `havn stream` and scheduled streams,
    which used to build them one at a time.
  - `havn stream` and scheduled streams now validate the models before
    building them, as the web UI already did, and stop the stream on an
    error-severity finding.
  - Retries apply to the failed script or model, not to the whole step, so a
    retried ingest step no longer runs its successful scripts a second time.
  - A model refused by a `policies.deny` rule fails the stream everywhere.
  - Every run of a stream logs its scripts and models in `_havn.run_log` under
    one pipeline run id and appears in Job Results (`_havn.job_runs`), also
    when it was started with `havn stream` or by the scheduler.
  - A stream with an unknown step action fails before anything runs.
  - A run that breaks off with an error of its own (it cannot be planned, or
    something fails outside a script or model) still sends the stream's
    webhook and the pipeline alert.
  - The blocking `POST /api/stream/{name}` endpoint runs through the same
    engine. It no longer forces a full rebuild of every model after an
    ingest; models whose inputs got new data are rebuilt by change detection,
    as in every other run.
- **The web UI and the scheduler no longer run at the same time.** Under
  `havn serve --schedule`, a scheduled run that comes due while a run started
  from the UI is in progress waits for it to finish (the wait shows as
  lateness in the schedule history), and starting a UI run while a scheduled
  run is in progress is refused with a message naming the scheduled run.
  Blocking endpoints that write to the warehouse (`POST /api/stream/{name}`,
  `/api/transform`, `/api/run`, `/api/seeds`) answer 409 while another run
  holds it, and starting a job from the UI while another run is in progress
  now answers 409 instead of running it alongside. Scheduled runs can still
  overlap each other when `scheduler.max_concurrent` is above 1.
- **Cancelling a run waits until nothing is writing.** Cancel in the web UI
  starts no new step; a running script is stopped (as a timeout stops it)
  and a model being built finishes. The run reports those and ends only
  then, so the next run cannot start while the cancelled one is still
  writing. A script that cannot be interrupted (blocked in a long call) keeps
  the run "cancelling" until it returns. A stopped script shows as cancelled,
  not failed.
- **The file watcher waits for running work.** With `havn serve --watch` or
  `havn watch`, an edit that comes in while a web UI or scheduled run is in
  progress is no longer built alongside it: the rebuild waits until the run
  ends (the watcher says so once) and then runs once for all the edits made
  meanwhile. A burst of saves builds once, two seconds after the last one.
  Under `havn serve` the rebuild uses the server's own connection.

- **havn runs on DuckDB 2.x as well as 1.5.** The dependency is now
  `duckdb>=1.5.2,<3`. On Python 3.11 and newer pip installs DuckDB 2; Python
  3.10 stays on 1.5, since DuckDB 2 needs Python 3.11. Two things to know
  before upgrading an existing project:
  - A warehouse file that DuckDB 2 has written cannot be opened by DuckDB 1.5
    again. Take a `havn backup` first if you may need to go back.
  - DuckDB 2 no longer accepts the arrow lambda syntax `x -> x + 1` by
    default. Models that use it fail with "Deprecated lambda arrow"; write
    `lambda x: x + 1` instead, which DuckDB 1.5 also understands.
- **Other dependencies have upper bounds.** typer, fastapi, uvicorn, pyarrow,
  numpy, rich, sqlfluff, watchdog, prometheus_client, pyyaml and
  python-multipart are capped below their next major version, so a future
  breaking release is not installed until havn has been tested on it. pytz
  and tzdata are versioned by year and stay uncapped.
- **`tzdata` is a dependency.** DuckDB 2 reads time zones through Python's
  zoneinfo, which has no time zone database on Windows without it.

- **The web UI opens faster.** Every page used to be downloaded before the
  first one appeared: 1.6 MB of JavaScript (426 kB compressed), plus the
  code editor's 1 MB, even for someone who only looked at the Home page.
  Now the first download is the app's frame and the Home page, 405 kB of
  JavaScript (122 kB compressed); in a measured load of Home the browser
  fetched 128 kB instead of 1.5 MB. The other pages, the editor and the
  agent sidebar are fetched when they are first opened, or before that:
  when the pointer or keyboard focus reaches their entry in the navigation,
  and in the background once the first page is on screen, so switching
  pages does not wait on a normal connection. Opening havn directly on any
  page (a bookmark, a reload, a shared link) fetches that page straight
  away. A model notebook or notebook opened before the editor was fetched
  fetches it then, for SQL completion and hover, and an AI Review sent while
  the agent sidebar is still downloading reaches it once it is there.
- **A tab left open across an upgrade recovers by itself.** After havn is
  updated, a page opened for the first time in an old tab asks for a file the
  new version no longer has. havn tries the download again, then checks
  whether the server now serves a newer version; if so it reloads once to
  pick it up (the browser still asks first if there is unsaved work), and if
  that does not help it says so and offers a Reload button. When the server
  is only restarting or the network dropped out, havn does not reload: it
  says the part could not be loaded and offers Retry, keeping everything on
  screen. Where the browser blocks storage (some embeds and private windows)
  havn never reloads by itself, since it could not remember having done so.
- Published dashboard links download less: they no longer include the
  dependency graph and the dashboard editor.

### Fixed

- **`havn migrate` keeps havn's own tables intact.** Moving a warehouse
  between DuckDB and DuckLake recreated every `_havn` table from a copy,
  which dropped its primary keys, NOT NULL rules and defaults. After a
  round trip, audit entries were written without an id and new masking
  policies came back without one; this also happened in 0.3.1. A warehouse
  from an older release could also arrive without the newer columns while
  being marked up to date, so signing in and creating users failed. The
  source's metadata is now brought up to date first (a source written by a
  newer havn is refused), and the rows are copied into the destination's
  own tables, so keys, defaults and the audit id sequence are kept.
- **Python models and macros on DuckDB 2.** DuckDB 2
  keeps a query result open until it has been read to the end, and refuses
  other work on that connection meanwhile. havn now finishes such results
  before registering macros, before a Python model's function runs and
  before its result is stored and whenever the function calls `ref()`, so
  macros register, Python models build and a model function that read one
  row with `fetchone()` no longer breaks the build or its next `ref()`.
- **Live models on DuckDB 2.** Advancing a live source failed with "Current
  transaction is aborted": havn probed for its own tables with a query that
  was allowed to fail, and DuckDB 2 aborts the whole transaction on any
  failed statement. It now looks the tables up in the catalog. The same
  applied to a live model with an aggregate assertion (`@assert sum(x) > 0`),
  which havn first tried as a row-level check, and to metadata a warehouse
  from an older release lacks: havn now decides before running anything.
- **Query plans and performance capture on DuckDB 2.** EXPLAIN ANALYZE in the
  web UI showed no timings, and `havn perf` recorded no plans, because
  DuckDB 2 lays out its JSON profile differently. Both layouts are read now,
  and on DuckDB 2 a build's peak memory and spill are its own (DuckDB 1.x
  only reports connection-wide high-water marks).
- **PIVOT queries through the query interface on DuckDB 2**, which were
  refused as non-SELECT statements, `DESCRIBE` and `SUMMARIZE` of a PIVOT
  included. `CREATE TABLE ... AS PIVOT` and `INSERT ... PIVOT` are still
  refused, as is `SHOW '<file path>'`.
- **Web UI actions that overlap no longer fail on DuckDB 2.** Running a
  script or contracts from the web UI, and the audit entries for queries,
  file edits, Ask and change sets, used the server's shared connection
  directly. DuckDB 1.5 made a second caller wait; DuckDB 2 refuses with
  "connection is busy". They now use their own cursor, like the rest of the
  server.
- **Error messages point at your SQL on DuckDB 2**, which underlines the
  offending token instead of marking one character.

- **Result tables keep their column headers.** Scrolling a query result
  scrolled the header row away with the rows: the table sat in two nested
  scroll boxes, and its sticky header could only stick to the inner one,
  which never scrolled. Every result grid now has one bounded scroller with a
  pinned header: the Query panel, the editor and model previews, Tables,
  Ask, notebooks, governance, dashboard widgets and the widget editor.
- **The code editor works offline.** Monaco was fetched from
  cdn.jsdelivr.net at runtime, so without internet access (an air-gapped
  install, a proxy that blocks the CDN) every editor sat on "Loading...",
  and each page load contacted a third party. The build now ships Monaco and
  havn serves it from `/monaco/vs`.
- **Queries that return a timestamp with time zone work.** Anything built
  from `now()` or `current_timestamp` failed in the UI and in `havn query`:
  DuckDB needs `pytz` to hand those values to Python, and it was not a
  dependency.
- **Saving a file no longer overwrites changes made elsewhere.** The editor
  sends the hash of the version it opened, and asks before overwriting a file
  that changed since (another tab, an agent, git, a havn command). A new file
  named after an existing one opens that file instead of replacing it with
  the template. Jumping to an error in another file, or opening a notebook,
  asks before discarding unsaved edits; unsaved notebook edits survive a tab
  switch; the browser asks before a reload or close loses unsaved work.
- **Query panel.** Results, errors and a run still in progress survive a tab
  switch. A failed query no longer leaves the previous rows under its error.
  The automatic LIMIT applies even when "limit" only appears in a comment,
  and "capped" is shown only when rows were actually left out, saying which
  limit applied, with a "Run without limit" button. Format keeps undo, keeps
  DuckDB operators (`->>`, `//`, `**`, `$name` parameters) intact and no
  longer overwrites what was typed while it ran. Explain and Export have
  their own busy states, a failed export shows a readable error in the panel,
  Enter in a parameter box runs, and Ctrl/Cmd+Enter works from anywhere in
  the panel. History lists every entry and a pick can be undone; Clear asks
  for a second click. The editor can no longer be resized past the window,
  hiding the results, and the split handles work from the keyboard.
- **Row cap and truncation.** The server skipped its row cap for any query
  containing the word "limit" (even in a comment) and for a LIMIT inside a
  subquery, and reported `truncated` for a result of exactly `limit` rows.
  Error excerpts (`LINE 1: ...`) quoted the internal paging wrapper instead
  of the query that was run.
- **`havn query`.** `--csv` and `--json` are written verbatim: through Rich,
  a long value split a CSV row across two lines and text such as `[bold]`
  vanished. Server errors print the message on stderr, not raw JSON on
  stdout, and `-n` stops the fetch instead of fetching every row.
- **Dashboards.** Undo said "Saved" after restoring widget changes the server
  never received; widget changes are saved as they happen, and Undo now says
  they cannot be undone. Failures show a message instead of only being
  logged, the widget editor stays open when a save fails and asks before
  discarding changes, and a double click no longer adds two widgets. The
  canvas below the filter bar is no longer cut off at the bottom, and the
  widget editor, settings and confirm dialogs no longer open behind a
  fullscreen dashboard.
- **Keyboard and screen reader access.** Sortable headers, tabs, expanders,
  file tree rows, the table and column lists, the result grid's pin menu
  (menu key or Shift+F10) and resize handles (arrow keys) work without a
  mouse. Dialogs trap focus and close on Escape, the command palette returns
  focus where it was, and icon-only buttons have names.
- **Confirmations before one-click data loss.** "Start fresh" (which deletes
  every project file and the warehouse), discarding a file's git changes,
  regenerating an ingest script, overwriting an existing secret, cancelling a
  job run, discarding a change set, and deleting a dashboard page or saved
  view now ask first. Running, rerunning, posting a review comment and
  uploading a file can no longer be submitted twice.
- **Failures that were only logged now show**, with a retry where it helps:
  loading the sidebar's files and tables, switching environments, the
  scheduler's "Run now", run details, notebook saves and dashboard writes.
- **Live models work on a plain DuckDB warehouse with current DuckDB.**
  Checking whether the warehouse is DuckLake ran a query that fails on a
  plain one, and inside an open transaction DuckDB (1.5.6, which
  `duckdb>=1.5.2` installs today) aborts the whole transaction on that
  failure: every live-model advance and refresh failed with "Current
  transaction is aborted". The check now reads the catalog instead.
- Overview counted models skipped as unchanged as failed runs. A first-time
  visitor who arrived on a deep link ends up back there after the tour.
  Enter on the tour's Back button went back and then forward again. Clicking
  a result cell threw when the page was opened over plain http on a LAN
  address (no clipboard API).

## [0.3.1] - 2026-11-27

### Fixed

- **A fresh install on Python 3.11 or newer got DuckDB 2.0, which havn does
  not support yet.** The dependency had no upper bound. Under DuckDB 2,
  macros failed to register and live models, Python models and performance
  capture broke. DuckDB is now capped below 2.
- **Anomaly detection could not fire.** Each build was compared with a
  baseline that already contained it, so with five or fewer recorded runs no
  spike of any size reached the threshold, and later ones were damped. The
  baseline is now the runs before the current one. Anomaly detection also
  never ran in parallel mode, which is what `havn transform` uses by default;
  it runs there now.
- **Scheduled runs were skipped while another run was in progress.** The
  scheduler only fired a schedule if it looked during the matching minute, so
  a 06:05 stream was lost when a 06:00 job took 20 minutes. A schedule now
  fires when a fire time fell since it was last evaluated; several missed
  fires become one run, and nothing from before the scheduler started is
  caught up.
- **A failed scheduled stream or job was reported as completed.**
- **`havn stream` carried on after a failed assertion.** A model rejected by
  an error-severity `@assert` did not fail the transform step, so the export
  step ran and the command exited 0.
- **`havn schedule` did not start for a project with only scheduled jobs.**
- **Runs started from the web UI** now build models the way `havn transform`
  does. They include models from installed packages, check
  `@source_freshness`, record performance data, take Pipeline Rewind
  snapshots, profile snapshot models and run anomaly detection. A stream
  started from the UI runs the steps and targets it defines (it used to run
  every ingest script, model and export), runs `seed` steps and retries per
  the stream's settings. Nothing downstream of a failed ingest script, seed
  or model runs, and no export runs after a failed load or transform. A UI
  transform run with a failed assertion is reported as failed.
- **The output panel** says why a model was skipped (stale source, upstream
  failure) where it used to say "(no changes)".
- **Editing settings from the UI or CLI wiped the comments in
  `project.yml`.** Adding or removing a connector, saving anomaly or database
  settings, editing a job and `havn migrate` now change the file in place:
  comments, key order, quoting and `${VAR}` references are kept, and the
  write is atomic. If an edit cannot be made without changing what the file
  means, havn falls back to a plain rewrite and logs a warning.
- **Changing a password did not end that user's sessions.** Existing tokens
  stayed valid for up to 30 days. They are now revoked, open WebSocket
  sessions close, and a token revoked while a request was in flight can no
  longer be re-cached.
- **First-run setup was reachable on a server running without `--auth`**, and
  two concurrent setup calls could both create an admin.
- **The static file route looked up network paths.** A crafted request made
  the server resolve a UNC path before rejecting it.
- **Parallel transform output** now shows each assertion with its detail, the
  high-null warning and what a Python model printed, as sequential output
  does. An error message containing Rich markup no longer crashes the report.
- **Model lineage rows could be lost** when several models were first built
  in parallel on a fresh warehouse.
- **`havn transform` ignored `alerts: channels: [log]`** unless a Slack or
  webhook URL was also set.

### Changed

- **Alerts cover every kind of run.** `alerts:` in `project.yml` was only
  honoured by `havn transform`. Streams (manual, scheduled and from the UI)
  and jobs now send the pipeline success or failure alert too. With
  `on_success` left at its default, a project with alerts configured gets a
  success alert per stream and job run.
- **The frontend is cached and compressed.** Hashed assets are served as
  immutable, `index.html` is revalidated by ETag, and text assets and API
  JSON are gzipped. A cold load of the app transfers about a quarter of the
  bytes it did. Missing assets return 404 where they used to return the app
  shell.
- **The periodic checkpoint runs off the request path**, so a large
  checkpoint no longer stalls every request.
- **The CLI starts faster.** `import havn.cli` dropped from about 360 ms to
  210 ms, and `havn --help` by about 240 ms, by deferring DuckDB, pydantic and
  package metadata until a command needs them.
- **Sign-in hardening.** Passwords are hashed with 600,000 PBKDF2 iterations
  (stored per user; existing users are upgraded at their next sign-in, which
  now takes about a third of a second). New passwords need at least 8
  characters; existing shorter ones still sign in. Ten failed sign-ins for
  one username within 15 minutes lock that username out until the window
  passes, from any address.
- **Dependencies.** `huey` is removed (it was never used: the scheduler is an
  in-process loop). `ruamel.yaml` is added for comment-preserving config
  edits.

## [0.3.0] - 2026-10-09

### Added

- **Row-level security.** Row policies per table (`havn rls`,
  `/api/governance/row-policies`, admin only, audit logged) filter rows for
  the roles and users they name, reading the viewer through `havn_user()`,
  `havn_role()` and `havn_attr('key')` over admin-managed user attributes.
  Aliases, CTEs, subqueries, joins, `UNION`, `LATERAL` and views over a
  protected table all read the filtered rows; the rewrite is checked against
  DuckDB's plan, and a query it cannot follow is refused.
- **Policies follow lineage.** A column derived from a masked column is
  masked the same way, `@pii` tags propagate downstream and `@declassify`
  stops them. A model that drops a row filter's column shows that policy's
  subjects no rows unless it says `@declassify rows`. `havn pii` lists
  classifications; `havn validate` and `havn check` warn about PII reaching
  gold or exported tables unmasked.
- **Governed Python.** Scripts, notebooks and jobs started by a user that
  masking or row policies apply to run in a separate process whose `db`
  sends SQL to the server, which governs it. `import duckdb`, opening the
  warehouse file and similar escapes are blocked (`governance:` in
  project.yml; see `docs/governance.md` for what this does and does not
  cover on each OS).
- **One governed read path.** `/api/query`, its CSV export, the semantic
  layer, dashboards, published links, scheduled reports and `havn ask` all
  run through `engine/governed_query.py`: read-only validation, masking and
  row policies, the role timeout and post-query masking.
- **Python models.** A `.py` file in `transform/` with an `@model` function
  (`from havn import model`) is a DAG node like a `.sql` file. Its config,
  `ref("schema.name")` calls and local helper imports are read without
  running it; it builds as a table, incremental or snapshot with the same
  strategies, assertions, blocking, run log and rewind as SQL, and rebuilds
  when its code or a helper it imports changes. `havn validate` checks it
  without running it, and the web UI creates, previews and labels it. The
  starter project includes one, `gold.magnitude_frequency`.
- **A warehouse per git branch.** With `branches: {enabled: true, base:
  prod}`, every branch other than main gets its own warehouse that starts
  empty and reads every model it has not built from the base, read-only.
  `havn branch status|build|diff|list|reset|clean`; `havn serve` follows git
  checkouts and Ship shows "Data changes on this branch". `havn ci generate`
  writes a base workflow and a PR workflow that posts the data diff as a
  comment and updates it on each push.
- **Published dashboards.** A read-only page at `/p/<key>` that works on a
  phone and shows when its data was built. Signed-in links run as the
  viewer; public links (admins only) run as a chosen user or role, can expire
  and be revoked, and only their hash is stored. Published pages run only the
  dashboard's saved queries, and can be framed by sites in
  `sharing.embed.allowed_origins`.
- **Scheduled reports.** A dashboard or one widget by email and Slack on a
  cron schedule, as the report's owner, with PDF, PNG and CSV attachments and
  an optional "only send when" condition. Charts need `havn[reports]`;
  without it reports carry tables and a text-only PDF. `havn reports
  list|send|preview`.
- **Ask the warehouse.** `havn ask "question"`, a Data → Ask tab and an
  `ask` MCP tool answer questions from `metrics/*.yml`: the model picks
  metrics, dimensions, grain, filters and a time range, and havn validates,
  compiles and runs that spec. Answers show the spec, the SQL, lineage and
  freshness; unanswerable questions list the closest metrics and suggest a
  definition. Providers: the Anthropic API or any OpenAI-compatible endpoint
  (Ollama, LM Studio), configured under `ai:`. Only catalog metadata is sent
  to the model unless you opt in. `havn ask --eval` measures accuracy on your
  own catalog.
- **Ask without an API key.** `ai: {provider: agent}` asks through the agent
  sidebar's CLI (Claude Code, Codex or Gemini CLI), already signed in, run
  headless with no tools. It is the default when no `ANTHROPIC_API_KEY` is set
  and one of those CLIs is installed.
- **Verified agent changes.** The agent sidebar's Review mode (now the
  default) and the `submit_change_set` MCP tool turn proposed edits into
  change sets that are checked before you apply them: read-only SQL check,
  validate, bind, affected unit tests, a scratch build with assertions and
  contracts, and a data diff against the real tables. `havn changes`.
- **Performance advisor.** Every model build records its duration, rows,
  memory, spill and the plan DuckDB ran, with operator timings, without
  running anything twice (`performance.capture_plans`). A build much slower
  than its own history is reported and alerted with a plan diff. Advice with
  evidence covers incremental candidates, join fan-out, views worth
  materialising, unused tables and more, each dismissable. `havn perf`,
  `havn perf --critical-path`, and Observe → Performance.
- **Telemetry export** (all off by default): Prometheus at `/metrics`
  with per-model build, freshness, job and pool metrics; OpenTelemetry traces
  for runs, models and API requests (`havn[otel]`); OpenLineage events per
  model build with column lineage.
- **Live models.** `@config live=true` refreshes an incremental model or view
  within seconds of new data landing from a webhook, CDC or API-poll source,
  in DAG order from bronze to gold. `{watermark}` in `incremental_filter`
  reads only what the model has not applied. `cdc_op=`, `cdc_seq=` and
  `cdc_deletes=hard|soft` apply inserts, updates and deletes, ignoring
  duplicate, replayed and out-of-order events. A failing refresh is rolled
  back, retried with backoff and alerted. `havn live`, Observe → Live, and
  lag on DAG nodes.

### Changed

- **`/metrics` is off by default.** Turn it on with
  `telemetry.prometheus.enabled: true` or by setting `HAVN_METRICS_TOKEN`.
- **Streaming landing tables carry a `_havn_seq` column.** Insert into them
  with a column list or `BY NAME`, not positional `VALUES`.
- `havn serve --auth` never follows git branches: users, tokens and policies
  live in the base warehouse.
- **`havn mcp` without a running server reads governed** as the role in
  `HAVN_MCP_ROLE` (default `editor`): masking, row policies and the `_havn`
  block apply. Set `HAVN_MCP_ROLE=admin` for the old behaviour.
- Editing a dashboard whose public link or scheduled report runs as a more
  privileged identity needs that privilege.
- Performance plans and build errors (`/api/perf/models`, `builds`, `diff`,
  `runs`) need editor access: they can carry literal values.

### Fixed

- Conditional masking policies are applied before the query runs;
  `SELECT email AS e` no longer escaped them.
- Table profiles no longer return unmasked min/max values. `/v1/sql`
  results are visible only to the user who ran them. Governed users are
  refused the raw warehouse export and the agent sidebar, and no longer see
  other users' notebook outputs, collaboration rows, diff samples or
  failed-assertion details. `_havn` metadata is admin-only through query
  surfaces.
- Dashboard filters bind multi-select, date-range and number-range values
  correctly (they were compared with `=`) and apply to the outermost query,
  where masking checks them.
- A view built in a deferred run referenced the defer target and failed once
  the run finished; it is now built as a table.
- Joining an already-open transaction sent a second `BEGIN`, which aborts the
  outer transaction in DuckDB.
- The DAG's incremental-model badge showed V, the view badge; it is now Δ.

## [0.2.31] - 2026-10-09

### Security

- **A viewer could write to the warehouse through `/api/query`.** The read-only
  check misread DuckDB escape strings (`E'\''`), dollar quotes, nested block
  comments and quoted identifiers, so a second statement could ride along
  (`DROP TABLE`, or making yourself admin). `EXPLAIN ANALYZE` also ran writes.
  Queries are now split the way DuckDB reads them and checked once more by
  DuckDB's own parser: exactly one `SELECT` or `EXPLAIN` of one.
- **Database files through the file API.** Any reader could download
  `warehouse.duckdb` or a backup, which holds every column unmasked. The file
  API now refuses to read, move or delete warehouse, WAL and backup files.
- **Masking bypasses.** `to_json(p)`, a bare row reference, `COLUMNS(...)`,
  `PIVOT`, `UNPIVOT` and `SUMMARIZE` returned masked columns in clear text to
  non-exempt roles; those queries are now refused. Creating, changing or
  deleting a masking policy needs an admin (editors could remove them), and
  the Masking page only offers those controls to admins.

### Fixed

- **Jobs skipped data-quality checks.** `havn jobs run`, scheduled jobs and
  jobs started from the UI built models without running their `@assert`s,
  and stored every build as good. Jobs now build models the way `havn
  transform` does: assertions run, a failed assertion blocks everything
  downstream, and tables are profiled for anomaly detection. A job still
  rebuilds every model by default; `full_refresh: false` in the job file
  skips unchanged ones (the scaffold's `incremental` job sets it). `havn jobs run` gains the `--force` and
  `--env` options the docs already described, and exits non-zero on failure.
- **Job and script timeouts.** A job's `timeout_minutes` now also limits the
  step that is running, notebooks run under the same timeout as scripts, and
  the idle check (no output, no CPU for 30 minutes) works again. A script can
  ask for longer with `# @havn: idle_timeout=<seconds>` (a notebook, in its
  first code cell). A notebook used as a
  pipeline step stops at its first failing cell.
- **Cron schedules.** `*/2` in the day-of-month field fired on even days, `*/3`
  in the month field picked the wrong months, `MON`, `JAN`, weekday `7` and
  `5/15` never fired, and a day-of-month plus day-of-week schedule needed both
  to match. Invalid schedules were accepted and never ran. Weekly and monthly
  jobs showed no next run.
- **Change detection.** Editing a macro now rebuilds the models that call it,
  and an edit to the whitespace inside a string literal is no longer ignored.
  Model names are case-insensitive, so `silver/Customers.sql` and
  `FROM silver.customers` are the same model (a mixed-case model rebuilds once).
- **Parallel runs** of a selection could build a model before an upstream it
  reached through an unselected view, and ignored `@source_freshness`.
- **Microbatch** windows processed while still open are redone once they
  close; late rows in them were lost with `lookback=0`.
- **Assertions and contracts.** A compound `row_count` assertion passed on an
  empty table, and `{previous}` in a contract compared a model with itself.
- **Unit tests** no longer pass when a column is cast to a lossy type, and CSV
  fixtures keep text such as `01234` as text.
- **`havn rename-column`** now renames `@config` keys (`unique_key`,
  `partition_by` and the like), aliases used in `GROUP BY`/`ORDER BY`/
  `QUALIFY`, and columns read through a subquery, and works on files saved
  with a byte order mark.
- **Defer and unit-test mocks** no longer make `schema.table.column` ambiguous
  when two schemas have a table of the same name.
- **Selectors:** `path:` accepts Windows paths, and `config.<key>:` matches
  custom keys and ignores case.
- **Snapshot models** see a change that moves a `|` between columns.
- **The semantic layer** quotes identifiers, so a dimension named `group` or
  `order` works.
- **Home's "Last run"** showed the length of the slowest step instead of the
  run: the run log recorded each step at the time it finished.
- **`havn init`** into a directory that already has files refuses instead of
  overwriting `.env` and `project.yml`; `--force` adds only missing files.
- **Environments.** An unknown `--env` or `.havn-env` name is an error
  instead of silently using another warehouse, and `havn env show` reports the
  environment builds actually use.
- **Backups.** `havn backup-verify` and `backup-list` compare against the
  recorded checksum, a restore is verified first and swapped in atomically,
  and `--keep` must be at least 1.
- **`havn mcp`**: build output no longer lands in the JSON-RPC stream.
- **A new project passes `havn lint`**, and `havn packages list` exists as
  documented.
- **CSV connector**: a path containing a quote produces a working script.
- **Web UI.** Ship offers to initialise git in a project without one; Settings
  → Resources saves with authentication on and reports errors; undo on a
  dashboard no longer fires while typing; the agent sidebar recovers when the
  connection drops mid-answer; opening files quickly no longer shows the wrong
  file; wiki pages in "Other" are listed; dialogs trap focus and close on
  Escape; the Query toolbar no longer wraps its buttons.

## [0.2.30] - 2026-10-09

### Fixed

- **Nordic letters in scripts and models on Windows.** Project files (SQL
  models, ingest and export scripts, YAML, `.env`) were read in the Windows
  default encoding, so `'Tromsø'` in an ingest script landed in the warehouse
  as `'TromsÃ¸'`. They are now read as UTF-8. A byte order mark is ignored,
  and a file that is not valid UTF-8 still falls back to the old encoding,
  so existing cp1252 files keep working.
- **The Docker command in the docs.** `docker run ... ghcr.io/chraltro/havn
  serve` replaced the image's `serve --host 0.0.0.0`, so the server listened
  only inside the container. The docs now leave the command off.

### Changed

- New project site and README: current screenshots, a real terminal session,
  plainer wording, and the job file and deploy examples brought up to date.

## [0.2.29] - 2026-10-09

### Changed

- **New raw data reaches tables without `--force`.** A `table` model that reads
  a source such as `landing.*` directly is rebuilt when a successful ingest,
  import, connector sync or seed was logged after its last build, and the
  models below it follow in the same run. A `table` whose input model was
  rebuilt in an earlier, narrower run (`havn transform silver.x`) is rebuilt
  on the next run too; before, it was skipped as unchanged for good. Data
  written into `landing` outside havn still needs `--force`.
- **Interrupted deploys can be undone.** A deploy cut short by a server
  restart now keeps its pre-deploy snapshot on the record. Home lists it under
  **Needs attention** and Ship's deploy history marks it interrupted, both
  with a **Restore** button (`POST /api/deploys/{id}/restore`). Nothing is
  rolled back automatically at startup: a restart rewriting production on its
  own is worse than a visible flag.
- **One table list on the Query page.** The sidebar's Tables pane is hidden
  on Data > Query, which has its own list (click to insert, columns, masking
  marks). It stays on every other page.

## [0.2.28] - 2026-10-09

Most of what dbt v2 offers (validation, modeling, selectors, defer, packages),
a web UI rebuilt around reviewing and shipping changes, and a hardening pass
on top.

### Upgrade notes

- **Approvals given before this release no longer count.** An approval is now
  pinned to the commit it was given on, and old ones carry no commit, so open
  PRs need approving again.
- **Snapshots and re-run-safe incrementals run on every transform**, and the
  models below them rebuild in the same run. Before, they were skipped once
  built, so new source data never arrived.
- **With sign-in on, non-admins can deploy to `prod`, `production` or `live`
  only code already merged into the base branch.
- sqlglot is pinned to `>=26.17,<30`.

### Validation and types

- **Bind pass.** `havn validate` now resolves every model's SQL through the
  DuckDB binder against a throwaway in-memory shadow catalog, reporting bind
  errors with line and column: wrong arity, unknown functions, operator
  overload failures, missing columns (including on upstreams that have never
  been built), missing struct keys, ambiguous references, aggregation without
  `GROUP BY`, set-operation arity mismatches. Reads no rows, writes nothing,
  about 3 ms per model. `--no-bind` opts out.
- **Validation reflects the file, not the last build.** A model's fresh SQL
  shadows its stale built table, so a rename or retype upstream is caught
  before the build rather than during it.
- **The pre-build gate no longer skips runs that include ingest.** It runs
  after ingest and before the first transform.
- **Known boundary, stated plainly:** the binder does not catch value
  conversions. `CAST(some_varchar AS INTEGER)` binds clean and fails at run
  time. dbt v2 has the same boundary.
- **Column contracts.** Contract YAML takes a `columns:` block (name, type,
  optional `nullable` and `description`) plus `strict:` and `on_widen:`.
  Declarations are checked before the build against the bind pass, so a
  break is caught on a warehouse where the table does not exist yet, and
  again after the build against the live table.
- **`havn validate --schema-drift`** (or `validation.schema_drift: warn`)
  reports a model whose output shape moved since its last build, contract or
  no contract. Off by default.
- **`havn check` rejects unknown `@config` keys and unsupported
  `materialized` values** with a did-you-mean. `materialised=table` used to
  build a view in silence.
- **Two SQL files resolving to the same `schema.name` now fail discovery**
  naming both paths, instead of one being dropped from the DAG.
- New `_havn.model_columns` table records each model's columns at build time;
  `GET /api/models/{name}/columns` reads it.

### Web UI

- **New navigation.** A rail down the left edge with five destinations: Home,
  Build, Data, Observe and Ship, plus Agent and Settings at the bottom. It
  becomes a bottom bar on a phone. The 17 tabs are grouped under them.
  `Alt+1`–`Alt+6` still jump between sections. Old URLs (`/develop`, `/explore`,
  `/configure`, `/develop/data-sources`) still work and are rewritten to the new
  ones.
- **Omnibox.** The top bar's search box opens the command palette
  (`Ctrl/Cmd+K`), which finds models, tables, files and commands.
- **Environment pill.** Shows the active environment and turns red for
  `prod`, `production`, `prd` or `live`.
- **Home** replaces Overview once the warehouse has data:
  - health tiles for models, checks, the last run and the warehouse with its
    last backup;
  - a ranked **Needs attention** list covering failed builds, failed checks
    (with **See rows**), broken contracts, late sources and anomalies from the
    last 7 days;
  - the last 24 hours of runs;
  - every model per layer marked fresh, changed, not built, failing or blocked.

  The Observe item in the rail shows a badge with the number of errors. Backed
  by `GET /api/home`.
- **Ship** reviews a change (a havn PR) before it merges:
  - the models it changes plus their upstream and downstream, as a graph;
  - **Build**, which runs the branch in an isolated copy of the warehouse and
    shows which tables' data and schemas differ;
  - approve and request changes;
  - a merge gate matching exactly what merge enforces (approval, no requested
    changes, no conflicts, clean tree), plus a recommended passing build of the
    latest commit. Merging without a current build asks for confirmation.

  Backed by `GET /api/prs/{id}/review`.
- **Metric delta.** A PR build evaluates every semantic-layer metric whose
  model the change affects, on the base warehouse and on the build. Ship shows
  the base value, the branch value, the change, and a 12-month sparkline of
  both.
- **Deploy.** `havn deploy <env>`, `POST /api/deploys`, and Ship after a merge
  all build a git ref in an environment's warehouse. The code comes from a
  worktree of that commit, and only models that differ there are rebuilt
  (`state:modified+`). Those models are snapshotted first: data, views,
  missing objects and build state. If any fails, every one of them is
  restored, so a failed deploy leaves the environment exactly as it was.
  Every deploy is recorded in `_havn.deploys`.
- **Independent approval.** The author of a PR can't approve it, and merge
  counts only other people's approvals. With auth on, the PR routes take the
  author, reviewer and merging user from the session instead of the request
  body, which previously let anyone approve as anyone. Only admins can turn off
  a PR's approval requirement.
- `Ctrl/Cmd+S` saves the open file.

### Editor

- **Live error markers** in `transform/*.sql`: bind diagnostics 400 ms after a
  keystroke, SQLFluff warnings on save and after 1.5 s idle, with a count in
  the toolbar. Backed by the new `POST /api/bind`, which returns positioned
  diagnostics plus the inferred output and upstream schemas.
- **Hover shows inferred column types**, for the model's own output columns
  and `alias.column` references into upstream models.
- **`F12` or Ctrl/Cmd+Click on a `schema.model` reference opens the file that
  declares it**, resolved through the model's real path so `@config schema=`
  overrides are followed (the old `transform/{schema}/{name}.sql` guess is
  gone from every jump).
- **Preview a single CTE** from a `Preview` link above it or Ctrl/Cmd+Shift+
  Enter at the cursor, via the new `POST /api/sql/ctes`. Recursive CTEs are
  refused.
- **`F2` renames a column across files**, in the model that defines it and
  every downstream model that reads it, including references that only appear
  in `WHERE`, `JOIN`, `GROUP BY`, `ORDER BY`, `HAVING` or `QUALIFY`. A
  downstream `SELECT *`, `COLUMNS(...)`, `UNION BY NAME` or a YAML mention is
  reported as a blocker before anything is written. Right-click offers
  **Find column references**. Also `havn rename-column MODEL COLUMN NEW`.
- `PUT /api/files` takes a batch of files and writes all or none, with per-file
  hash checks and rollback.
- Fixed: the whole-model preview sent no row limit and shipped mid-file
  `@assert` lines to DuckDB as SQL.
- Fixed: the editor's column cache never expired, so a rebuilt model kept
  offering its old columns for the rest of the session.
- Fixed: lint violations were reported at the wrong line for every model with
  a modern `@config` header; a directive below the SQL also produced a
  spurious "unparsable section".
- `POST /api/lint/file` needs only `read` when `fix` is false.
- **Model workbench.** Opening a `transform/*.sql` file wraps the editor in a
  workbench: a lineage strip (upstream and downstream models, one click to
  open), an inspector beside the code with Preview, Checks, Columns and Runs,
  and an action bar that says whether the model is unsaved, changed since its
  last build or failing checks, and how many downstream models depend on it.
  **Build + downstream** runs the `model+` selector after saving. Failed
  `@assert` lines are highlighted in the editor with the failure inline;
  **Show rows** previews exactly the rows a failed check counted, and
  **+ add @col** starts a doc line for an undocumented column. Backed by the new
  `GET /api/models/workbench?path=`. The toolbar's Save / Run Model / Run
  buttons moved into the action bar for model files.

### Testing

- **Model unit tests.** Declare fixture rows for a model's upstreams and the
  rows it should produce in `tests/unit/*.yml`. Each test runs on a throwaway
  in-memory DuckDB with your macros registered and reads nothing from the
  warehouse, so a test cannot pass because of what happens to be built. Row
  comparison is type-drift proof and order-insensitive by default.
- `havn test` runs the suite (`--model`, `-v`), `havn check` includes it,
  `GET /api/unit-tests` and `POST /api/unit-tests/run`, a `run_unit_tests`
  MCP tool, and an Observe > Unit Tests panel. `havn init` scaffolds
  `tests/unit/` with an example.

### Modeling

- **`@config on_schema_change=append_new_columns|ignore|fail|sync_all_columns`**
  for incremental models. Staging and target are compared on name and type,
  both directions, before any write. The default now refuses a removed column
  (which used to diverge silently) and a retyped column (which used to round
  a `DOUBLE` 20.5 into an `INTEGER` 21). Schema actions are recorded in the
  run log.
- **Incremental writes are transactional.** The ALTER, DELETE, UPDATE and
  INSERT of a `delete+insert` or `merge` run commit together or not at all.
  Previously a failing INSERT left the target missing the rows it had just
  deleted.
- **`@config materialized=ephemeral`.** Never built; every consumer gets the
  query prepended as a `__havn_`-prefixed CTE with references rewritten.
  Chains and the ephemeral's own CTEs are hoisted in dependency order. Runs
  report it as `inlined`.
- **Snapshot models (SCD2).** `@config materialized=snapshot, unique_key=...`
  keeps row-level history with `valid_from`, `valid_to`, `is_current` and
  `row_hash`. `strategy=check` (optionally `check_cols=`) or
  `strategy=timestamp, updated_at=`; `hard_deletes=ignore|invalidate|
  new_record`. Config names and values match dbt's. Meta column names and a
  `valid_to_current` sentinel are configurable under `snapshots:` in
  `project.yml`. Runs are idempotent; a duplicate key in the query fails
  before any write; `--force` never drops history. This is row history, not
  the whole-warehouse restore points of `havn snapshot` / `havn rewind`.
- **Microbatch incremental strategy.** `incremental_strategy=microbatch` with
  `event_time`, `batch_size` (`hour`/`day`/`month`/`year`), `begin` and
  `lookback` cuts a run into UTC windows; the model filters on `{start}` and
  `{end}`. Each window commits in its own transaction and is recorded in
  `_havn.batch_state`, so a failure at window 17 of 30 leaves sixteen
  committed and the next run resumes. `havn transform --event-time-start/
  --event-time-end` backfills a range.

### Running

- **Graph selectors on `havn transform`:** `+x`, `x+`, `+x+`, `n+x`, `x+n`,
  `@x`, fnmatch wildcards (`gold.fct_*`), `tag:`, `path:`, `config.<key>:`,
  `state:modified`, comma for intersection, `--select/-s` and `--exclude/-x`.
  `havn ls` dry-runs a selector. Jobs gain `exclude:`. `POST /api/transform`
  and the MCP tools take the same grammar.
- **`@config tags=daily,finance`** for `tag:` selectors. Tags are not part of
  the content hash, so retagging does not rebuild.
- Fixed: targeted runs (`havn transform gold.orders`) wrote an empty upstream
  hash to `model_state`, so the next full run spuriously rebuilt the model.
- Fixed: `gold.fct_*` and any other partial wildcard silently matched no
  models in job targets.
- Fixed: `havn diff` in changed mode compared against an empty upstream hash
  and reported nearly every model as changed.
- **Defer.** `havn transform --defer` builds in the active environment while
  reading every model it has not built from the environment's `defer:`
  target (`environments.<name>.defer: <other env>` in `project.yml`). Writes
  always land locally. What is redirected is decided by the live DuckDB
  catalogs, so `landing` tables, seeds and sources fall through with no
  declaration. The limitation is DuckDB's file lock: the attach fails while
  another process holds the target open for writing, so `--defer-snapshot`
  defers to a consistent copy instead (`COPY FROM DATABASE` when the target
  is free, the newest verified backup when it is locked). `havn env show`
  and `GET /api/environment` report the target and whether it can be opened
  right now. No manifest or `--state`; havn needs the other environment's
  file.
- Model existence and column probes are scoped to the current database, so
  an attached second warehouse cannot be mistaken for the local one.

### Lineage and performance

- **Column lineage rewritten on `sqlglot.lineage`** with a conformance suite
  that uses DuckDB `DESCRIBE` as ground truth. Nested subqueries, every
  UNION branch, `SELECT * EXCLUDE/REPLACE`, `UNPIVOT` and `ASOF JOIN` are now
  exact; `PIVOT`, `LATERAL` and struct field access are documented as
  approximate. `docs/lineage.md` matches the suite.
- **Impact analysis reports downstream models that only filter, join, group
  or order on a column**, with the clause named.
- **Full-project lineage on 1000 models drops from about 20 s to about 150
  ms.** The catalog was read once per dependency; it is now read once per
  pass. Each model's SQL is also parsed once per pass instead of four times.
- New `benchmarks/bench_parse.py`.
- The `sqlglot` floor is now 26.17, the first version carrying token
  positions.

### Reuse

- **Packages.** Share models and macros between projects. Declare them under
  `packages:` in `project.yml` as `{name, git, rev}` or `{name, path}`, then
  `havn packages install`. Sources are cloned into `havn_packages/` and
  pinned by `havn_packages.lock`, which is committed; a later install
  reproduces the locked commit unless you pass `--upgrade`. A branch `rev`
  is accepted but warns, because it is not a pin.
- **Package namespacing.** A package's schemas become `<pkg>_<schema>` and
  its references to its own models are rewritten to match, so a package
  author writes plain `silver.customers` and a host project can never lose a
  name to one. Override per schema in the package's `havn_package.yml`; a
  real collision raises `DuplicateModelError`.
- **Package macros** register between the built-in library and the project,
  so project macros win, with package-scoped module names so two packages
  can both ship `macros/utils.py`.
- `havn packages install|list|remove`, a `package:` selector, `GET
  /api/packages`, `POST /api/packages/install`; package models are labelled
  in the DAG panel and the file tree, and the editor warns that the next
  install overwrites edits to an installed file. Package models are visible
  to every command and endpoint that lists or builds the DAG, including
  sentinel, Pipeline Rewind, the notebook paths, promote-to-model, unit
  tests and freshness reporting. `havn lint --fix` refuses a path inside
  `havn_packages/`.
- The DAG panel takes a graph selector: Preview highlights the matching
  nodes, Run selection builds exactly that set. The header shows the active
  environment's defer target with a green or amber dot for whether it can be
  attached right now.

### Security

The four items below were found by a review of this branch before release;
none of them shipped in a released version.

- `POST /api/bind` no longer executes caller-supplied SQL against the
  warehouse. The bind pass builds its shadow catalog in a private in-memory
  DuckDB database with no attachment to the warehouse, seeded with empty
  typed tables from `information_schema`, so a buffer cannot write to, read
  from or escape into the real catalog. The shadow turns off
  `enable_external_access` and locks its configuration before any model SQL
  runs, so `read_csv`, `read_text`, `glob`, `COPY ... TO`, `ATTACH`,
  `INSTALL` and `LOAD` all fail inside it. Buffers sent to `/api/bind` and
  to the MCP `bind_model` tool go through the shared read-only validator
  first and are never bound if they fail. The route takes a read-pool
  connection, not a writable handle.
- Package `git:` sources are restricted to `https://`, `ssh://` and
  `git@host:path`. `ext::`, `file://`, bare local paths, `git://` and
  `http://` are refused; a package on this machine belongs under `path:`.
  Installing a package imports and registers its Python macros, and the docs
  now say so.
- The in-memory connection `havn test` runs model SQL on has external access
  disabled and its configuration locked.

### Fixed before release

- A build whose severity=error assertion failed was logged as `success` in the
  run log. It is now `error`, with the failing checks in the message, on every
  build path.
- A PR created, approved or commented on in the web UI could never merge. Those
  actions write `.havn/prs/<id>.json`, and `havn serve` holds
  `.havn/serve.json`, so the merge's dirty-tree check always refused. It now
  ignores havn's own PR records and runtime files. New projects also gitignore
  `.havn/serve.json`.
- Polling a PR build or a deploy could briefly see no record, because each
  save deleted the row and then re-inserted it. Saves now update in place.
- Merge also ignores every environment's warehouse file, and new projects
  gitignore `*.duckdb` rather than only `warehouse.duckdb`. Adding a `prod`
  environment used to leave an untracked `prod.duckdb` that blocked every merge.
- The offline starter data had 3 earthquakes, not the 25 its notebook
  promises, so `gold.region_risk` built empty and failed its own check on every
  offline first run.

- F2 column rename corrupted the open file when it had unsaved changes. The
  rename is refused until the file is saved, and afterwards the buffer is
  reloaded from disk instead of being patched with disk offsets.
- F2 on a CTE's own alias could silently rename a same-named column of an
  upstream model. A rename whose target is not the model on screen now asks
  first, naming the model, the column and the number of files.
- Hover types and F2 did not resolve upstream columns when the model spelt
  a table in mixed case or quoted it.
- A bind result could overwrite a fresher column lookup with a narrower list
  from the last build, hiding a real column from completion.
- The editor kept one Monaco model per file ever opened, kept the previous
  file's error count after a switch, and claimed Monaco's own `inmemory:`
  buffers in its file opener.
- Microbatch models with an ephemeral upstream could never build: inlining
  round-tripped the SQL through sqlglot and turned `{start}` into
  `{'start': start}`. Placeholder masking now wraps every round trip of
  model SQL, inlining and defer alike.
- Catalog probes across the engine, CLI, MCP server and API describe only
  the current database. Under `--defer`, a model the target also holds was
  profiled with both warehouses' columns, `havn diff` reported columns that
  were never local, and unit-test mocks were typed from the other
  environment.
- A microbatch backfill with `--event-time-end` in the future stranded the
  model: future windows were recorded as done and later runs found no
  window to process. The range is clamped to now, future windows are never
  recorded, and the resume cursor reads only closed windows.
- `havn rename-column` left `@assert`, `@col` and `@grain` lines untouched,
  so the next build failed its own assertion. Directive lines are renamed
  too.
- `incremental_strategy=append` bypassed `on_schema_change` and inserted
  positionally, so a reordered projection wrote every value into its
  neighbour's column and reported success.
- A built snapshot could not switch `hard_deletes` to `new_record`; the
  required `is_deleted` column is now added and backfilled.
- Two concurrent transform runs in one process could interfere through the
  defer rewriter: a run started without defer had another run's redirects
  applied, and a short deferred run detached the target out from under a
  longer one. The rewriter is scoped to the run and the attach is
  refcounted; two runs deferring to different environments coexist.
- `havn rename-column` did not see installed package models from the CLI
  and, from the API, wrote edits into `havn_packages/` which the next
  install deleted. Package sites are now blockers on both paths.
- `POST /api/lint/file` let a viewer read `.sql` files in a sibling
  directory through a prefix-based containment check, and returned file
  contents on a check. Fixed, and `POST /api/bind` got the same
  containment fix.
- A `path:` package that was the project directory or an ancestor of
  `havn_packages/` copied itself recursively; a failed copy escaped as a
  traceback and left a partial checkout. Both refused or contained now, and
  install removes checkouts the lock names but `packages:` no longer
  declares.
- `havn env show` crashed on an empty `environments:` block; `havn ls
  state:modified` on a project with no warehouse listed nothing; `POST
  /api/transform` returned 200 with empty results for a mistyped selector
  (now 400 with the warnings); `havn lint --fix` prepended a blank line to
  headerless files; a batch file write naming one file two ways wrote it
  twice; `--defer-snapshot` leaked a warehouse copy in the temp directory
  when the attach failed.

- A failed severity=error assertion stopped its descendants once, but a plain
  rerun skipped the rejected model as unchanged and built everything below it
  on the rejected data. A rejected build is now remembered and keeps blocking
  -- on every build path (transform, jobs, the web pipeline) and for children
  built on their own -- until its checks pass.
- Snapshot and incremental models (microbatch included) were skipped on every
  run once built, because only their SQL was compared: scheduled runs recorded
  no new history and loaded no new windows. Snapshots and every incremental
  that is safe to re-run now run each time (a plain `append` with no
  `incremental_filter` would duplicate rows, so it keeps the old rule), and a
  model whose parent was rebuilt in the same run is rebuilt too, so new data
  reaches the tables below it.
- A rolled-back deploy left the microbatch windows it had processed marked
  done, so the next run skipped past rows the rollback had removed. Rollback
  now restores that progress too.
- A snapshot with `strategy=timestamp` and a NULL `updated_at` added another
  current row for its key on every run. It is now refused before anything is
  written.
- An approval now counts only for the commit it was given on, and merge merges
  that commit. Commits pushed after an approval used to merge unreviewed.
- Opening a change with approval already waived needs an admin, as editing one
  already did.
- With sign-in on, only an admin can deploy code that is not yet merged into
  the base branch to a production environment.
- A crafted package name in `havn_packages.lock` could make
  `havn packages install` delete a directory outside the project. Lock names
  are validated and deletes stay inside `havn_packages/`.
- A package upgrade that failed (offline, the remote moved, or a local copy
  that stopped part way) deleted the working checkout. The new revision is now
  cloned or copied beside it and swapped in only when complete.
- Column lineage came back empty on sqlglot 29, with the error logged only at
  debug level. It works again, a total failure is logged as a warning, and
  sqlglot is capped below 30.
- On Windows: API and MCP paths came back with backslashes (the workbench and
  Home answered 404), `havn diff` could not match changed files,
  `rename-column` turned LF files into CRLF, package removal failed on
  read-only git objects, and a deploy could report success while it still held
  the target warehouse open.
- The Quality page's pass rate counted every past run of every check,
  including checks since deleted, so it disagreed with Home. It now shows the
  latest result of each check the project still declares.
- Query results drew `***`, `!=` and `->` as font ligatures. Data now renders
  exactly as stored.
- Ctrl+K opens the command palette from inside the code editor too, with
  the caret in the search field.
- Query-box autocomplete kept eating the qualifier: picking a column for
  `c.cus` left `customer_id` with the `c.` gone. It now replaces only the
  word being typed, and also completes `schema.table.column`, unaliased
  table names (`orders.id`) and unqualified tables in `FROM`. The list floats
  under the caret instead of pushing the Run toolbar down, accepting a
  suggestion can be undone with Ctrl+Z, Enter after a finished word makes a
  new line, and nothing pops up inside strings, comments or numbers.

### First impression

- README leads with `pip install havn`; the clone-and-npm chain moved to the
  from-source section. The wheel ships the built web UI.
- README shows a screenshot of the web UI instead of a commented-out
  placeholder.
- New docs page, **What havn Supports** (`docs/limitations.md`): per-area
  tables of supported, partial, not supported and planned.

## [0.2.27] - 2026-08-04

### Security

- **Read-only query surfaces** now block four more bypasses of the
  `sql_safety` validator, each of which let a `viewer` read arbitrary
  server-readable files through `/api/query`, the semantic layer, the
  importer preview, and the MCP `query` tool:
  - `json_execute_serialized_sql(json_serialize_sql('...'))` executes SQL
    nested inside a string literal. String literals are stripped before the
    validator's scans run, so the inner query was completely invisible to it.
  - `glob()`, `sniff_csv()`, `read_duckdb()`, the `parquet_*` metadata
    readers, `postgres_query()`/`mysql_query()`, `arrow_scan()`, and the
    spatial file readers were missing from the file-access blocklist.
  - `FORCE INSTALL` / `FORCE CHECKPOINT` put the real verb in second
    position, past the leading-keyword check. Transaction and catalog
    statements (`BEGIN`, `COMMIT`, `USE`, `COMMENT`, `ANALYZE`) are now
    rejected too.
  - A bare double-quoted data filename in table position
    (`FROM "warehouse.duckdb"`) resolves as a replacement scan relative to
    the server's working directory. 0.2.26 only caught path-shaped names.
- **Dashboard widget queries** now apply column masking. `/api/dashboards/
  {id}/widgets/{wid}/query` and `/query-batch` ran raw SQL with no masking at
  all, so any `viewer` could read unmasked PII by putting the column in a
  widget. Cached results are now keyed by role as well, so an admin's
  unmasked rows are never served to the next viewer.
- **`/ws/agent`** now requires the `write` permission. It authenticated the
  connection but never authorized it, so a `viewer` token could drive a
  coding agent inside the project directory with the server process's
  privileges (arbitrary file write and shell execution).
- **`GET /api/secrets`** no longer reveals the first and last two characters
  of every secret. For short or prefixed values that is a meaningful chunk of
  the plaintext; the masked form is now length-only.

### Fixed

- **Dependency extraction** no longer drops a real dependency when a CTE
  shares a model's name. `WITH orders AS (...) ... JOIN bronze.orders`
  resolved to no dependencies at all, which put the model in the wrong DAG
  position and left it un-rebuilt when its upstream changed.
- **`@config` parsing** no longer truncates values containing commas. A
  composite `unique_key=customer_id, event_date` parsed as
  `customer_id` alone, silently degrading an incremental `delete+insert` to a
  partial-key delete: loading a new date for an existing customer **deleted
  that customer's entire history**. `incremental_filter=WHERE x IN (1,2)`
  was truncated the same way.
- **Incremental models with NULL unique-key values** no longer duplicate on
  every run. `=` and `(k) IN (...)` evaluate to NULL rather than TRUE for a
  NULL key, so those rows were never deleted before the re-insert. Both
  `delete+insert` and `merge` now compare keys with `IS NOT DISTINCT FROM`.
- **Switching a model from `view` to `incremental`** no longer wedges it.
  The "table exists" probe counted views, so every subsequent run failed with
  `Binder Error: Can only delete from base table` until the view was dropped
  by hand.
- **Generic `@assert` expressions** are evaluated against every row instead
  of one arbitrary row. `@assert amt > 0` reported *pass* on a table
  containing a negative value. Aggregate predicates (`sum(amt) > 0`) keep
  their previous single-row semantics, and `row_count` now works inside a
  compound expression.
- **Compound assertions** are no longer silently truncated to their first
  term. `@assert row_count > 0 AND row_count > 99999` matched the `row_count`
  builtin and discarded everything after it, always reporting *pass*.
- **Adding an `@assert` or `@grain` to an already-built model** now triggers
  a rebuild. Both are stripped from the hashed query text, so change
  detection skipped the model and the new check never ran.
- **`accepted_values`** escapes embedded single quotes instead of breaking
  out of the SQL literal.
- **Dependency cycles** raise a `CircularDependencyError` naming the models
  and their files, instead of surfacing a bare `graphlib.CycleError`
  traceback through the CLI, the API, and the scheduler.
- **Pipeline run history** no longer reports failed runs as successful.
  `GET /api/history/runs` rolled up status with `MAX()` over the status
  *strings*, and `'success' > 'failed' > 'error'` alphabetically, so any run
  with at least one successful step reported success.
- **Dashboard widget timeouts** are enforced. `SET statement_timeout` is not
  a DuckDB setting, so it raised on every call, the exception was swallowed,
  and `WidgetQueryRequest.timeout` was a no-op. Widgets now use the same
  interrupt-based governor as `/api/query`.
- **`havn pr show` / `havn pr review`** no longer raise `NameError` on every
  invocation (a missing import).
- **`havn query`** against a running `havn serve` now reports server-side
  errors instead of deleting a valid `.havn/serve.json` and failing with a
  lock error. `HTTPError` subclasses `URLError`, and the broad clause came
  first.
- **Login rate limiting** is guarded by a lock. The unsynchronized
  read-modify-write let concurrent attempts exceed the cap, and the eviction
  sweep could raise `dictionary changed size during iteration` out of the
  login handler as a 500.
- **The agent sidebar** works under `havn serve --auth`. Neither its
  `/api/agents` fetch nor its `/ws/agent` connection carried the token, so
  the panel sat in a permanent 3-second reconnect loop. Its model list was
  also stale and contained a model ID that does not exist.
- **Merge and Close on a pull request** no longer throw `ReferenceError`:
  `PrDetail` used a `showConfirm` prop it was never passed, so both buttons
  did nothing.
- **`havn init`** scaffolds a project that passes its own `havn lint`. The
  sample bronze model referenced the USGS `magType` column with its original
  camel case, which the scaffolded rule set rejects.

### Changed

- `pip install -e ".[dev]"` now installs both `httpx` and `httpx2`.
  starlette 1.0 moved its `TestClient` to `httpx2` and deprecated the `httpx`
  backend; neither is a dependency of starlette itself. Declaring both clears
  the `StarletteDeprecationWarning` on every test run and keeps the suite
  working when starlette drops `httpx` support.
- `CLAUDE.md` corrected where it had drifted: `havn diff --full`, the
  location of API endpoints (`server/routes/`, not `server/app.py`), the
  scheduler implementation, and the frontend's TypeScript usage.

## [0.2.26] - 2026-07-16

### Security

- **Read-only query surfaces** now also reject DuckDB replacement-scan file
  reads written with double quotes (`SELECT * FROM "/etc/passwd"`). 0.2.25
  blocked only the single-quoted form, but DuckDB resolves a double-quoted
  path in table position as a file read too, so swapping the quote character
  bypassed the check on `/api/query`, the semantic layer, the importer
  preview, and the MCP `query` tool. Ordinary quoted identifiers
  (`FROM "gold"."my orders"`) are unaffected: only path-shaped names
  (containing a slash, backslash, or URL scheme) are rejected.

## [0.2.25] - 2026-07-16

### Security

- **Read-only query surfaces** now reject DuckDB "replacement scan" file
  reads (`SELECT * FROM '/path/file.csv'` / `FROM 'https://...'`). Previously
  the read-only validator only blocked file-access *functions*
  (`read_csv`, `read_parquet`, and so on), so a bare string path in table position
  slipped through and could read any server-readable file or reach external
  URLs. Covers `/api/query`, the semantic layer, the importer preview, and
  the MCP `query` tool (all share `havn.engine.sql_safety`).
- **`GET /v1/export/duckdb`** now requires the `execute` permission instead
  of `read`. Column masking is enforced at query time, so a raw warehouse
  download let a read-only `viewer` retrieve unmasked PII; editors and
  admins keep the data-portability path.
- **Column masking** no longer leaks when a table is referenced without its
  schema (e.g. `SELECT c.email AS x FROM customers c`). The pre-query
  rewriter now matches masking policies by table+column for schema-less
  references, and the masked-column filter/sort/join guard covers them too.
- **`POST /api/semantic/query`** now applies the same post-query masking
  backstop as `/api/query`, so a metric surfacing a masked dimension can't
  return unmasked values when the pre-query rewrite can't be applied.

### Fixed

- **Change detection** now rebuilds an incremental model when only its
  `@config` settings change (`unique_key`, `incremental_strategy`,
  `incremental_filter`, `partition_by`, `watermark`): previously the
  content hash covered only the query body, so config-only edits were
  silently skipped.
- **Parallel transforms**: a severity=`error` `@assert` (or a `@grain`
  uniqueness check) failing inside a multi-model DAG tier now reports
  `assertion_failed` and blocks downstream models, matching the sequential
  path. Previously the parallel worker reported such models as `built` and
  let bad data cascade.
- **`@watermark` incremental filter** no longer permanently drops source
  rows that tie the boundary watermark value. With a `unique_key` the filter
  is now inclusive (`>=`) so tied late-arriving rows are re-read and
  upserted; it is also NULL-safe on an empty target and works for integer
  watermark columns (the old `'1900-01-01'` sentinel forced a string
  comparison).
- **Scheduler**: cron-scheduled orchestration jobs no longer fire twice per
  matching minute (the once-per-minute dedup key was recorded under a key the
  guard never read). Scheduled streams now honor their configured
  `retries`/`retry_delay`, consistent with manual and server pipeline runs.
- **Notebook database ingest** now passes the configured connection
  parameters instead of the connection object's `__dict__`, which had nested
  the real settings under `params` and caused every value to fall back to its
  default (localhost / empty password).
- **`havn backup`** no longer leaks its write connection (and skips the WAL
  flush) when `CHECKPOINT` raises; the connection is always closed.
- **`havn backup-restore`**: the backup-restore command was renamed from
  `restore` (it was shadowed by the Pipeline Rewind `restore` command, so it
  was unreachable). The model-restore `havn restore MODEL --run ...` is
  unchanged.
- Removed a dead, unreachable duplicate `havn validate` command definition
  (the reachable one lives in the project CLI module; the `havn check`
  command covers model-level validation).

### Documentation

- **CLI reference corrected against the actual CLI.** `havn transform`
  documented a non-existent `--parallel` flag (the real flag is
  `--sequential`; parallel is the default). `havn diff` documented
  non-existent `--changed` / `--all` flags (the real "everything" flag is
  `--full`; `--exit-nonzero-on-change` was undocumented). `havn migrate`
  documented `--target` instead of `--to`.
- **`havn version` is no longer described as "show havn version."** It
  manages warehouse versions with Parquet-based time travel; the package
  version is `havn --version` / `-V`. The in-app wiki had two conflicting
  `havn version` sections; the incorrect duplicate was removed.
- **Documented `havn metrics` (list/query/sql) and `havn mcp`**, added in
  0.2.24 but missing from both CLI references.
- **README** no longer lists a `havn docs` command, which does not exist.
  Model documentation is generated from the warehouse schema and
  `@description` / `@col` directives and is browsable in the web UI.

## [0.2.24] - 2026-07-09

### Added

- **Semantic layer**: declare metrics once in `metrics/*.yml` (model,
  measure, dimensions, time dimension, filters) and query them
  consistently everywhere. `havn metrics` lists definitions,
  `havn metrics sql` shows the compiled SELECT, `havn metrics query`
  runs it (routing through a live `havn serve` like `havn query` does).
  API: `GET /api/semantic/metrics`, `POST /api/semantic/compile`,
  `POST /api/semantic/query` (masking policies apply). The compiler
  validates dimensions/grains against the declaration and escapes time
  literals, and every compiled statement passes the same read-only SQL
  validation as `/api/query`.
- **MCP server**: `havn mcp` starts a Model Context Protocol stdio
  server (no SDK dependency) so AI agents like Claude Code can work
  against the warehouse. Tools: `query` (read-only), `list_tables`,
  `describe_table`, `list_models`, `get_model`, `model_lineage`,
  `run_history`, `list_metrics`, `query_metric`, and `run_transform`
  (omitted with `--read-only`; creates Pipeline Rewind snapshots when
  enabled). Reads route through a running `havn serve` when it holds
  the warehouse lock, falling back to a direct read-only connection.
- The read-only SQL validator moved to `havn.engine.sql_safety` so the
  query API, dashboards, collaboration cells, semantic layer, and MCP
  server share one implementation (`routes/query.py` re-exports the old
  names for compatibility).

- `havn run` now accepts `--env`, matching every other pipeline command.

### Fixed

- `havn tables` and `havn history` crashed with "too many values to
  unpack" whenever a `havn serve` was running for the project: both
  unpacked the server-routed result into three variables after a fourth
  field (`truncated`) was added to `_fetch_via_server`.
- The dashboard widget cache never cached anything: writes ran on a
  read-only cursor from the read pool AND used `INTERVAL ? SECOND`,
  which is a DuckDB parser error — both failures were swallowed by a
  bare `except`. Cache writes now run on the write connection with the
  parameterizable interval form, and the cache key includes the
  widget's SQL so editing a query immediately misses stale entries
  instead of serving the old result until the TTL expires.
- `/api/query` silently dropped `offset` when no `limit` was given and
  the SQL had no LIMIT clause, re-serving page 1 to paginating clients.
  The response now also includes `row_count` (declared in the client
  types but never sent).
- Environment overrides that introduced a *new* connection mutated the
  parsed YAML in place (`.pop("type")`), stripping the connection type
  from the stored config object.
- Dashboards (web): a failed batch query left every widget spinning
  forever with the error only in the console; out-of-order batch
  responses could overwrite newer filter results (now sequence-guarded);
  drill-down fetch errors were swallowed, freezing the drill view; and
  History run-detail responses arriving after collapse/re-expand could
  attach to the wrong run.
- Wiki (web): page prose is now HTML-escaped before rendering (a raw
  `<` previously parsed as markup), and a failed page load shows a
  styled error with Retry instead of a fake "Error" page.
- Orchestration (web): interval/range/retry/timeout number inputs no
  longer snap to defaults mid-edit; values are clamped on blur and at
  save, so clearing a field can't emit `NaN` into a cron expression.
- `importer.preview_query` now enforces the platform's read-only SQL
  validation before embedding the query in its wrapper statement.

## [0.2.23] - 2026-06-12

Patch release: macro hot-reload fix.

### Fixed

- Macro hot-reload was silently broken on the DuckDB file backend:
  ``reset_macro_state()`` cleared the per-connection reload counters
  that the versioned internal UDF names (``_udf_<name>_<gen>``) rely
  on. The next registration collided with the existing
  ``_udf_<name>_0`` (DuckDB cannot replace a Python UDF), the error
  was swallowed as "already exists", and the public MACRO alias kept
  pointing at the old function. Editing ``macros/*.py`` on a running
  ``havn serve`` looked reloaded in the logs but queries kept running
  the old code. The counters now survive reloads.

### Tests

- Nightly suite repaired: hot-reload tests now exercise the production
  watcher contract (``force_reload=True``), the parallel-scheduler
  stress test asserts descendant-only blocking (siblings of a failed
  model still build), the migrate tests catch ``typer.Exit`` (newer
  typer vendors click, so the installed click's ``Exit`` is a
  different class), and an autouse fixture resets the server deps
  singletons after every test so no API test can leak its warehouse
  into the next one. Full suite: 1423 passing including slow tests.

## [0.2.22] - 2026-06-12

Query editor release: named query parameters, safer limits, and a
streaming-export fix. 1351 tests pass (up from 1345).

### Added

- Query parameters: the Query panel detects named `$name` placeholders
  and shows a Parameters row above the toolbar. Values are bound
  server-side as DuckDB prepared-statement parameters (no string
  interpolation, so values cannot inject SQL). Numbers and true/false
  are sent typed; everything else is sent as text and can be cast in
  SQL (`$day::DATE`). The `params` field is accepted by `/api/query`,
  `/api/query/explain`, `/api/query/explain-analyze`,
  `/api/query/profile`, and `/api/query/export-csv`.
- Run selection: with text selected in the editor, Run / Ctrl+Enter
  executes only the selection.
- The editor draft, parameter values, and query history survive tab
  switches and reloads. History entries record the parameter values
  used and show relative timestamps, and the dropdown gained a Clear
  button. Shortcut labels show Cmd instead of Ctrl on macOS.

### Fixed

- CSV export was completely broken ("No open result set"): FastAPI
  closes yield-dependency DB cursors before a StreamingResponse body
  runs, so the export endpoint now manages its own read cursor for the
  lifetime of the stream.
- The Explain button rendered an empty plan: the structured plan was
  passed to the viewer as raw text. The visual plan tree now renders.
- Queries ending in a `-- line comment` no longer break the auto-LIMIT:
  the client previously spliced the query into a one-line subquery
  string (commenting out the wrapper); the limit now travels in the
  request body and the server-side wrap is newline-safe.
- Running a query while the Plan tab was active left the results pane
  blank; the view now switches back to Table.
- Ctrl+Enter can no longer start a second query while one is running.

### Documentation

- API reference: documented `params`, the role-based query timeouts
  (admin 300s / editor 120s / viewer 60s; the old "30s" claim was
  outdated), and the previously undocumented explain and export-csv
  endpoints.
- Getting started: the Query panel section claimed JSON export exists
  (it does not); it now describes parameters and run-selection.

## [0.2.21] - 2026-06-09

UX/UI and accessibility release (backfilled entry; see the GitHub
release notes for full detail).

- "Run Sample Pipeline" no longer gets stuck on "Running...".
- New Model dialog follows the active theme; dialogs close on Escape;
  the Data Sources import flow is keyboard-operable.
- Native browser alerts replaced with in-app messages; run-status dots
  carry text labels for screen readers.

## [0.2.20] - 2026-06-09

Bug-fix and security release (backfilled entry; see the GitHub release
notes for full detail).

- #28: fresh `havn init` projects no longer fail on "Run All" with
  `ModuleNotFoundError: No module named 'pandas'`.
- Security: fixed an unauthenticated path-traversal in the SPA
  catch-all route and a notebook sandbox escape exposing `_havn`.
- Query Cancel button aborts the running query; DAG glow, wiki links,
  autocomplete race, and several smaller correctness fixes.

## [0.2.19] - 2026-05-15

Comprehensive stability, security, and performance sweep across the whole
codebase, plus a small agent-sidebar markdown improvement. Every change
strengthens an existing feature. 1340 tests pass (up from 1300).

### Security

- Path traversal in `/api/files/*` switched from string-prefix to
  `Path.is_relative_to`, closing the Windows sibling-directory bypass.
- Webhook receive endpoint (`POST /api/webhook/{name}`) now requires
  `HAVN_WEBHOOK_SECRET_<NAME>` or `HAVN_WEBHOOK_SECRET` (or explicit
  `HAVN_WEBHOOK_OPEN=true`). Payload capped at 5 MB; table name
  double-quoted.
- Query validator rewritten: strips strings and comments before parsing,
  walks CTE bodies via balanced-paren skipping, rejects file-access
  functions (`read_csv`, `read_parquet`, `httpfs_*`) including
  quoted-identifier variants, blocks multi-statement queries.
- `CREATE/DROP MASKING POLICY` interception now requires write permission
  (was reachable via the read-only query route).
- Dashboard filter injection closed via strict ASCII identifier regex.
- Snapshot capture / restore validates model names; all paths into SQL
  go through a safe-quoter and pass `is_relative_to` checks before any
  file write.
- `create_version` rejects table refs containing path-traversal characters
  before writing parquet.
- Importer (`read_csv`, `ATTACH`, `CREATE TABLE ... FROM _import_src`)
  validates every identifier and SQL-escapes every literal.
- Notebook ingest cells switched to `is_relative_to` and SQL literal
  escaping for filesystem paths.
- `/metrics` accepts optional `HAVN_METRICS_TOKEN` bearer auth.

### Stability

- WriteQueue worker survives `concurrent.futures.InvalidStateError` so a
  cancelled future cannot permanently stall the write path.
- WeakKeyDictionary backs the per-connection default-catalog map, so
  closed connections do not leak entries or produce wrong-catalog
  routing after `id()` recycling.
- Pipeline SSE `start_stream` race fixed: atomic check-and-set via a
  single locked `_start_operation` call.
- SSE event loop converted from a 300 ms busy poll to a
  `threading.Condition` so listeners are pushed.
- DuckDB extension installation runs once per process under a lock.
- `os.cpu_count() or 2` everywhere it was previously assumed non-None.
- Circuit breaker: time-windowed failure decay; exponential backoff
  actually applied on repeated probe failures; manual `reset` clears
  `_open_attempts` too.
- Agents (Claude, Codex, Gemini): each `send_message` kills any prior
  subprocess before spawning a new one, so a rapid second message no
  longer leaks the first process.
- Collaboration `SessionManager` got a re-entrant lock around every
  mutation; HTTP and WebSocket callers can no longer race past
  `_max_sessions`, double-evict, or corrupt `_connections`.
- Snapshot metadata DB uses one long-lived connection per project
  instead of open/close per helper call. Dead cached connections are
  detected and replaced.
- GC over expired snapshots is now O(N) (single GROUP BY) instead of
  O(N^2).

### Correctness

- Unique-key column names are validated before being interpolated into
  incremental `MERGE`/`DELETE+INSERT` SQL.
- Incremental queries are wrapped in a subquery before appending
  `WHERE`, so trailing `GROUP BY` / `ORDER BY` / `LIMIT` / `;` do not
  produce malformed SQL.
- `parse_depends` collects every `@depends_on` line, not just the first;
  explicit + auto-extracted refs are unioned in discovery.
- `row_count >= N` no longer parses as `>` followed by literal `= N`;
  regex alternatives reordered longest-first.
- Cron parser supports range+step (`0-29/5`) and comma-separated
  patterns with steps.
- `mask_partial` typing matches behavior (`str | None`) and accepts
  `show_last=0` without producing wrong-length output.
- Contracts `freshness < 5m` now means 5 minutes, matching every other
  industry tool. `s` (seconds) unit added.
- CDC `sync_table_high_watermark` reports rows actually inserted by the
  current run, not the total target row count.
- CDC `reset_watermark` returns the number of rows that were deleted.
- Lint returns a 3-tuple in the empty-files early-out path (used to be a
  2-tuple).

### Performance

- 30-second authenticated-token validation cache (`_cached_validate_token`)
  drops repeated single-thread write-queue lookups; `invalidate_token_cache`
  is called from user delete and user update so a role or password change
  takes effect immediately rather than lagging the cache TTL.
- DuckLake `status()` cached for 5 seconds; hot endpoint no longer
  triggers a Postgres round-trip per call.
- Frontend bundle split via Vite `manualChunks`: Monaco, react-vendor,
  icons, sql-formatter, dashboards, DAG, and notebooks. Main bundle
  dropped from 1308 kB to 481 kB (gzip 341 kB to 115 kB).
- TablesPanel guards against stale fetches via request-id ref.
- AgentSidebar and PipelineContext sessionStorage writes are debounced
  so per-chunk streaming does not serialize the whole log every paint.
- `_pinned_udfs` is a bounded deque (10000 entries) so long-running
  servers with many hot reloads do not accumulate dead closures.

### Frontend

- Agent sidebar markdown now renders `[label](url)` links as clickable
  anchors (open in a new tab) instead of showing the raw markdown syntax.

### Cleanups

- Removed `image_prompts.md`, `havn-dashboard-rubric.md`,
  `brand-preview.html`, and a stale benchmark result file.
- `mkdocs.yml`, `pyproject.toml`, README, CONTRIBUTING, getting-started:
  repo URL updated from `chraltro/db` to `chraltro/havn`.
- `_dp_internal` references in `.claude/rules/*.md` replaced with
  `_havn` (matches actual schema name).
- PLATFORM_REPORT.md rewritten from scratch; v0.1.0 snapshot was four
  releases out of date.
- `docs/masking.md`: documents all 14 masking methods, uses correct CLI
  command names (`havn mask add/list/remove`).
- `docs/cli-reference.md`: adds entries for `shell`, `explain`, `rewind`,
  `sentinel`, `pr`, `flight`, `streaming`, `migrate`.
- `docs/api-reference.md`: documents the decoupled SSE stream API
  (`/start` + `/events`) and the webhook auth headers.
- `docs/configuration.md`: secrets CLI now correctly documented as
  shipped (was marked "not yet available").
- `CONTRIBUTING.md`: corrected the obsolete `cli.py` / `transform.py`
  single-file references; CLI and engine are now packages.
- Vitest scope: now includes only `src/**`, so Playwright e2e specs are
  no longer collected as unit tests.
- AgentSidebar test updated for the `model` field on start messages.
- SortableTable global `tr:hover td` CSS rule scoped via class.
- `_is_read_only_connection` probes via `duckdb_databases()` instead of
  creating-then-dropping a real macro on the catalog.

### Tests

- `tests/test_sweep_fixes.py`: 37 regression tests covering query
  validation, cron parsing edge cases, depends_on accumulation, circuit
  breaker decay, webhook auth, path traversal, write queue cancelled-future
  survival, unique_key validation, snapshot/versioning identifier
  validation, mask_partial edge cases, and freshness unit semantics.
- `tests/conftest.py`: `shared_project` and `shared_client` fixtures
  available to all test files.

## [0.2.18] - 2026-05-03

A large release combining a feature roadmap (15 features across 5 phases)
with a sweep of correctness fixes uncovered by a real-world test-run
review (CTE scoping in lineage/check, diff non-determinism on aggregated
decimals, progress bar floods on non-TTY, and several API edges).

### Added

- **`havn shell`**: psql-style multi-line REPL with readline history,
  `\dt`/`\d`/`\dn`/`\df` slash commands, `\timing`, `\copy`, server-aware
  routing through `havn serve`.
- **`havn explain <model>`** with `--analyze`, `--json`, `--raw`. Surfaces
  DuckDB's plan tree using the existing `engine/explain.py` primitives.
  API counterpart at `GET /api/models/{name}/explain[?analyze=true]`.
- **`havn diff --exit-nonzero-on-change`**: exit code 2 when models have
  row/schema changes, for CI gating. Composes with `--format json`.
- **`havn init` seeds `.sqlfluff`**: relaxed default config (excludes
  RF03/AM05/ST06/LT05) so new projects don't drown in violations on
  idiomatic SQL.
- **Model directives**:
  - `@grain <cols>`: synthesises a uniqueness assertion post-build.
  - `@owner <label>`: propagates onto every assertion result for alert
    routing.
  - `@assert ..., severity=warn|error`: assertions can warn-only
    (continue) or halt downstream models on failure.
  - `@source_freshness <table>, max_age=24h, on=<col>, severity=`:
    pre-build contract; stale sources skip the model and (for error
    severity) cascade-skip downstream.
  - `@watermark <col>`: one-line incremental sugar that synthesises the
    `WHERE` clause; equivalent to writing the full `incremental_filter`
    by hand.
- **Downstream models are skipped** with status
  `skipped_upstream_blocked` when an upstream errors or fails an
  error-severity assertion.
- **`havn freshness --sources`** with `--source-min-rows N`: surfaces
  upstream row counts and max-on-column timestamps from each model's
  `@source_freshness` contracts. Resolves "fresh model on top of
  zero-row source". API counterpart accepts `?include_sources=true` and
  `?source_min_rows=N`.
- **Stdlib PII macros** (`havn.stdlib.pii`): `mask_email`, `mask_phone`,
  `mask_fnr`, `mask_credit_card`, `mask_ip`, `hash_consistent`.
  Auto-registered for every project, even those without a `macros/`
  directory. User macros with the same name shadow stdlib (warning
  logged). `havn macros` lists stdlib entries with origin tag.
- **`policies.deny` in `project.yml`**: column-level deny-list
  ("column X may not appear in schema gold"). Caught at compile time
  by `havn check` AND enforced at build time by `havn transform`
  (denied models marked `policy_denied` before any tier executes).
- **`havn watch --route <glob>`**: filter watched paths and rebuild
  only the matching model, not the whole DAG.
- **Editor "Run on save" toggle**: persists in localStorage; saves
  chain into `runSingleModel` for transform `.sql` or
  `runCurrentScript` for `ingest/export .py`.
- **TablesPanel structured docs**: per-column descriptions on hover
  and inline rail; model-level grain / owner / description block above
  the column list.

### Fixed

- **CTE scoping in `havn lineage`**: multi-source models with CTEs
  mis-attributed columns because `_extract_sources` defaulted
  unqualified columns to `depends_on[0]` and CTE references leaked
  into the table alias map. Now builds a separate `cte_alias_map`,
  threads it through, and resolves unqualified columns from the
  per-SELECT FROM/JOIN scope (with information_schema as tiebreaker).
- **CTE false positives in `havn check`**: false-positived on CTE
  columns (e.g. `flows.inflow_nok` got looked up against
  `silver.fact_transactions`) and on `b.*` star expansions (sqlglot
  represents them as `Column(name="*", table=b)`). Now builds a CTE
  name set + per-CTE column set, validates qualified CTE-column refs
  against the CTE outputs, and short-circuits `name=="*"` tokens.
- **`havn lineage` CLI now opens the warehouse** so `SELECT *` and
  unqualified columns can resolve via `information_schema`.
- **`havn diff` non-determinism**: reported +N/-N on identical content
  because `EXCEPT` is type-sensitive (temp-rebuilt columns drift on
  DECIMAL/DOUBLE precision from `SUM`s). Switched to MD5 hash of the
  per-column VARCHAR projection with a presence-prefix NULL sentinel
  (`V:` / `N`) that can't shape-collide with real data.
- **DuckDB progress bar flood on non-TTY stdout**: `enable_progress_bar`
  writes carriage-return updates that turn into thousands of newlines
  when stdout isn't a TTY. Now gated on `sys.stdout.isatty()` / `TERM`
  with a `HAVN_PROGRESS` env override.
- **`POST /api/transform` with no body**: returned 422; body is now
  optional via `Body(default_factory=...)`.
- **Unknown `/api/*` GETs returned the SPA `index.html`** with status
  200; the catch-all now 404s anything under `/api/`.
- **`havn query` truncation** at the server-side 50k row cap was
  silent; now surfaces a yellow warning to **stderr** (so CSV/JSON
  piped output stays clean) when the response's `truncated` flag is
  set.
- **`havn lint` defaults dropped RF03**
  (unqualified-reference-in-single-table) from the correctness rule
  list; it fires on idiomatic SQL and produced ~37 violations on a
  12-model project. Also pinned
  `unqualified_single_table_references=allow` in the pyproject
  sqlfluff config.
- **`run_assertions` early-returned on empty list**, so a model with
  only `@grain` (no `@assert`) never had its grain check run.
  Removed the early return; grain now always evaluates.
- **`havn check` caught `policy.deny` but `havn transform` built the
  model anyway**. Hoisted deny evaluation into `_evaluate_deny_rules()`
  called from `run_transform`; both sequential and parallel runners
  now pre-mark denied models as `policy_denied` before any tier
  executes.
- **Parallel runner blocked every later tier on ANY previous-tier
  failure**. Made blocking dependency-aware via `_is_blocked()`
  walking the actual `model.depends_on` graph; siblings of
  failed/denied models now build correctly.
- **`check_freshness` with `include_sources`** crashed on
  timestamp-with-timezone columns when pytz wasn't installed. Cast
  `MAX(<col>)` to VARCHAR in SQL so the value never crosses the
  DuckDB to Python boundary as a Python timestamp.
- **`_parse_duration`** now warns and falls back to 24h on malformed
  input (previously crashed with `ValueError` on `max_age=invalid`).
- **`parse_assertion_specs`** strips unrecognized `severity=`
  qualifiers (e.g. `severity=critical`) instead of leaving them in the
  expression where they crash `_evaluate_assertion` as bad SQL.
- **Shell statement detector rewritten** as a single forward pass:
  `SELECT 1; -- trailing comment` now correctly recognised as
  complete. Comment-swallowed semicolons and unterminated string
  literals handled correctly.

### Internal

- New `_havn.source_freshness` table; `_havn.assertion_results`
  migrated with `severity` + `owner` columns.
- `SQLModel` gains `grain`, `owner`, `source_freshness`, `watermark`,
  `assertion_specs`. `AssertionResult` gains `severity`, `owner`.
- `generate_structured_docs` surfaces grain/owner/source_freshness per
  model so the SPA can render them.
- `register_macros()` always loads `havn.stdlib.*` (even with no user
  `macros/` dir); user macros override on name collision.
- ducklake-extension tests skip with a `requires_ducklake` marker
  (probes once per session) when the extension can't be installed
  from `extensions.duckdb.org`, instead of failing with HTTP 403
  noise.

## [0.2.17] - 2026-04-29

Two regressions caught by the post-publish end-to-end re-test of 0.2.16.

### Fixed

- **`havn history` and `havn tables` now route through a running server**.
  0.2.13 added HTTP-routing for `havn query` so the warehouse-locked-by-server
  case stops being a dead-end, but `tables` and `history` were left on the
  direct DuckDB-open path. They now use the same sidecar-lockfile + HTTP
  fallback chain as `query`. End-to-end re-test confirmed: a no-op rerun
  produces a `havn history` output that includes both built and skipped
  rows from the server-side `_havn.run_log`.
- **`havn lint` no longer chokes on `@`-prefixed directives**. The linter
  stripped only legacy `--`-prefixed directive lines before handing SQL to
  SQLFluff, so canonical-syntax models produced 6 spurious `PRS`
  (parsing) violations against `@config materialized=table, schema=...`
  lines. Stripping now uses the engine's `_META_PREFIXES` set, which
  recognises both forms. End-to-end re-test confirmed: 6 PRS violations
  dropped to 4 real issues (AM04 unknown-result-columns from `SELECT *`,
  RF04 keyword `month` as identifier, AM05 unqualified joins) instead of
  being smothered by the parse failures.

## [0.2.16] - 2026-04-29

Closing the remaining loose ends from the candidate-test pass: the
history surface, lint experience, a flaky streaming test, lockfile
recovery on SIGKILL, and the welcome tour.

### Added

- **`havn lint --style`**. The default `havn lint` now runs a
  correctness-only rule set (ambiguity, references, unused CTEs,
  NULL-equality, blocked words, control flow, cast type). Layout,
  naming, and capitalisation rules are off by default and can be
  re-enabled with `--style` for a one-off cleanup pass. A project-level
  `.sqlfluff` overrides both. End-to-end against an aligned-`AS` SQL
  block: 135 violations -> 1 (the one being a real `AM04` "unknown
  number of result columns" issue, which is correctness).

### Fixed

- **Skipped transforms now appear in `_havn.run_log`** with
  `status='skipped'` and the same `pipeline_run_id` as their siblings.
  Previously a no-op pipeline run produced an empty `run_log` even
  though `_havn.job_runs` reported `steps_skipped=12`. `havn history`
  renders skipped rows in dim style so they don't crowd out the real
  events.
- **Stale `.havn/serve.json` lockfile is auto-cleaned**. `havn query`
  now checks whether the recorded PID is still alive before HTTP-routing
  and removes the lockfile if the server was SIGKILL'd or crashed.
  Falls through cleanly to the direct DuckDB-open path. Cross-platform
  (Windows uses `OpenProcess` + `GetExitCodeProcess`; POSIX uses
  `os.kill(pid, 0)`).
- **Webhook flush worker no longer races
  `test_status_reports_backlog`**. The `FlushWorker` previously ran its
  first drain immediately on start, which meant a `POST /api/ingest/
  webhook/<source>` followed by `GET /api/streaming/webhook/status`
  could observe an empty backlog if the worker drained between the two
  calls. The worker now waits one `flush_interval` before its first
  drain. Test suite is now deterministic (verified across 3 successive
  full runs).
- **First-time tour no longer pollutes the OUTPUT panel with a 404**.
  When the "Exploring Data" step pre-fills a query and there are no
  tables yet, it now seeds a friendly placeholder SQL with `run=false`
  instead of auto-running and triggering a "Warehouse not found" 404.
  In addition, `QueryPanel` suppresses the 404 from the OUTPUT log
  entirely so it never reaches users; the inline error in the Query
  panel still surfaces.
- **`previewCurrentFile` now strips `@`-prefixed directives** as well
  as legacy `--` comment headers so the preview pane renders successfully
  for SQL files written in the canonical syntax.

### Changed

- **Welcome tour trimmed from 11 steps to 6**. The tour now covers
  Welcome -> Navigation -> Project -> Transforms -> Explore -> Ready.
  DAG, Quality, Connectors, Pipelines, and Warehouse layout are
  discovered through the in-app hint system instead, which surfaces them
  contextually when relevant. The "Writing Transforms" copy now
  references `@config` and the auto-extracted dependency model.

## [0.2.15] - 2026-04-29

Documentation sweep. The user-facing kit (templates emitted by `havn init`)
already used the modern `@`-prefixed directive syntax, but README, docs/,
the in-app wiki, and a few code paths still showed the legacy
`-- config:` / `-- depends_on:` / `-- assert:` SQL-comment form. New
contributors and AI assistants reading the docs were learning the wrong
syntax for new code. No engine behaviour changes; both syntaxes still parse.

### Changed

- **README.md**: rewritten transform example to use `@config` and to call
  out that dependencies are auto-extracted from `FROM`/`JOIN` clauses, so
  `@depends_on` is optional.
- **CLAUDE.md**: SQL transform conventions section updated; the example
  block uses `@config` and the directive list documents `@config`,
  `@depends_on` (with auto-extraction note), `@description`, `@col`,
  `@assert`. Legacy syntax noted as still parsing for back-compat.
- **docs/*.md** (mkdocs site): `transforms.md` rewritten end to end with
  the new directive table including `unique_key`, `incremental_strategy`,
  `incremental_filter`, `partition_by`. `quality.md`, `contracts.md`,
  `index.md`, `lineage.md`, `macros.md`, `seeds.md`, `sources.md` updated
  inline.
- **src/havn/wiki/pages/*.md** (in-app wiki): same migration as docs/, plus
  `sentinel.md` updated to mention auto-extraction.
- **.github/copilot-instructions.md** and **PLATFORM_REPORT.md**: updated
  to document the canonical `@`-prefixed form and auto-extracted
  dependencies.
- **internal_LIMITATIONS.md**: updated the hypothetical SQL-include design
  example to use `@include` rather than the legacy comment form.
- **`havn agent` system prompt** (`server/routes/agent.py`): the
  conventions block the agent receives now uses `@config` / `@assert`,
  documents auto-extraction, and notes that legacy SQL-comment syntax
  still parses.
- **New-model scaffold** (`server/routes/models.py`): the placeholder SQL
  written by `POST /api/models` now uses `@config materialized=...,
  schema=...`. The "already has config" check accepts both `@config` and
  the legacy `-- config:` prefix so existing user templates aren't
  double-prefixed.
- **Notebook -> model promotion** (`engine/notebook/conversion.py`): the
  generated `.sql` file now emits `@config`, `@depends_on`, `@description`
  in canonical form. Tests updated accordingly.

## [0.2.14] - 2026-04-29

Hotfix on top of 0.2.13. Two of yesterday's fixes were incomplete:

### Fixed

- **Failed transforms now actually reach `_havn.run_log` from the server
  pipeline path.** 0.2.13 fixed the CLI/library code path (`engine/transform/
  execution.py` and `orchestration.py`) but missed the parallel
  `server/routes/pipeline.py` orchestrator that the UI uses. End-to-end
  re-test confirmed: a deliberately broken bronze model now produces a
  `status='error'` row in `_havn.run_log` with `pipeline_run_id` and the
  full error message attached, instead of just a `_havn.job_runs.failure`
  with empty `step_details`.
- **`havn lint` now actually excludes the noisy layout rules.** SQLFluff's
  `FluffConfig.from_kwargs(exclude_rules=...)` expects a list, not a
  comma-separated string. 0.2.13 passed a string, so SQLFluff iterated
  character by character and silently excluded nothing (LT01 / ST06 / LT05
  still fired). Fix: pass the value as a Python list. End-to-end re-test
  confirmed: an aligned-`AS` model now reports 1 real violation (`AM04
  unknown number of result columns`) instead of 3 layout nags.

## [0.2.13] - 2026-04-29

### Fixed

- **`havn serve --port N` is now strict.** When `N` is busy and the user
  passed `--port` explicitly, the server exits with code 2 and a clear
  message instead of silently rebinding to a different port. Auto-port
  selection still works when `--port` is omitted, but only as a neighbor
  search of up to 10 ports with a loud yellow warning. Background: an
  end-to-end test harness drove three concurrent servers expecting ports
  3010/3011/3012 and silently landed on a stale leftover server because
  havn rebinds without telling automation callers.
- **`havn query` (and `havn tables`, `havn history`) now route through a
  running `havn serve`.** When `havn serve` is up, the warehouse file is
  process-locked by DuckDB and a separate `havn query` invocation used to
  fail with "IO Error: Cannot open file ... already open in PID N". The
  CLI now writes a sidecar `.havn/serve.json` on serve start, and the
  query command checks that lockfile and forwards to the server's
  `/api/query` endpoint when one is running. Falls back to the direct
  DuckDB path with a clear error when no server is running.
- **Failed transform steps now appear in `_havn.run_log` with their
  `pipeline_run_id`.** Previously, when bronze layer models ran in a
  parallel tier and one of them failed, the per-step error row was
  written to `run_log` with `pipeline_run_id=NULL`, so a query like
  `SELECT * FROM _havn.run_log WHERE pipeline_run_id=?` for a failed run
  returned only the success rows -- making it look like the failure
  vanished. The parallel-tier path now passes `pipeline_run_id` through to
  `_execute_single_model` for both success and failure logs.
- **Flight SQL server: `cursor_for` import was scoped to one branch.** The
  import sat inside the `if backend_factory is None` branch, so callers
  that injected their own backend (notably the test suite) hit a
  `NameError: cannot access free variable 'cursor_for'` inside `do_get`.
  Hoisted the import to the outer scope. `tests/test_flight.py` now
  passes (was failing on main against pyarrow's flight client).
- **OUTPUT panel duration formatter no longer rounds 6-second jobs to
  `(0.0s)`.** When the SSE `model_end` event arrived before the
  per-model `model_start` had set `nodeStartTimes[name]` (or when both
  fired in the same animation frame), the wall-clock fallback returned
  ~0ms and was preferred over the server-reported `duration_ms`. The
  formatter now prefers the server-reported duration whenever present
  and renders sub-second jobs as `(123ms)`, 1-10s as `(2.34s)`, longer
  jobs as `(2.3s)`.
- **Stale "Pipeline complete" hint clears on next run.** The hint host
  now listens for a `havn_dismiss_completion_hints` window event, which
  PipelineContext fires when `startAndConnect` begins a new run. The
  toast reading "Pipeline complete. Use the Diff tab next time..." used
  to linger on screen across a fresh run-in-progress, leading users to
  think the new run had already finished.

### Changed

- **Masking policies created when auth is disabled default to
  `exempted_roles=[]`** instead of `["admin"]`. In auth-disabled mode the
  local user is auto-granted the admin role, so the legacy default made
  every policy silently inert for the only user who exists. Both the
  server route and the frontend dialog adopt the new default; existing
  policies are untouched. To restore the old behaviour explicitly, pass
  `exempted_roles=["admin"]` in the API or check the `admin` box in the
  Masking dialog before saving.
- **`havn lint` excludes the noisiest layout rules by default.**
  `layout.spacing` (LT01 -- whitespace before AS), `structure.column_order`
  (ST06 -- wildcards-then-targets), and `layout.long_lines` (LT05) are
  excluded when no project-level `.sqlfluff` file is present, so lint
  output prioritises correctness over style nags. Users who want the
  full SQLFluff defaults can drop a `.sqlfluff` next to `project.yml`.

## [0.2.12] - 2026-04-29

### Fixed

- **Codex agent sidebar overhaul.** The sidebar was effectively unusable
  with OpenAI's `codex` CLI: a fresh "Hey" reproducibly returned
  `The command line is too long.` on Windows because the ~16 KB system
  prompt + wiki index were being passed as argv elements past the
  `CreateProcess` 32 KB limit. The adapter also targeted flags that no
  longer exist in current codex builds (`--approval-mode auto-edit`,
  `--instructions`), so even a short message hit malformed-CLI errors.
  - The prompt and project context are now piped through stdin via
    `codex exec - --json`, which sidesteps the Windows argv limit
    entirely.
  - Switched to valid current flags: `--full-auto` for auto mode (now
    upgraded to `--dangerously-bypass-approvals-and-sandbox` so Auto
    actually allows file writes; codex 0.125's sandbox layer was
    silently overriding `--full-auto` and `--sandbox workspace-write`
    when the project wasn't pre-registered as trusted in
    `~/.codex/config.toml`), `--sandbox read-only` for ask mode,
    `--skip-git-repo-check`, `-m <model>`.
  - `_parse_event` rewritten for codex 0.125's actual JSONL schema:
    assistant text now arrives via `item.completed` /
    `agent_message.text`, file edits via `item.completed` /
    `file_change`, command runs via `command_execution`. The legacy
    0.46 `agent.message.delta` / `agent.message` paths are kept for
    back-compat. `thread.started` / `turn.started` /
    `turn.completed` are correctly ignored.
- **Codex sidebar now keeps conversation history across turns.**
  `codex exec` is stateless, so each follow-up was starting a fresh
  session with no memory of prior messages, so users would say "make
  the change" and the agent would ask which change. The adapter now
  captures the `thread_id` from the first turn's `thread.started`
  event and routes follow-ups through `codex exec resume <id> -`,
  which preserves the entire conversation. The system prompt is
  injected only on turn 1 since the resumed session already has it
  in history.
- **Codex file edits trigger live editor reload.** The sidebar's
  open-file refresh hook keys off `tool_use` chunks named `Edit` or
  `Write` (Claude Code's tool names). Codex 0.125 emits its own
  `file_change` items instead, so edits made by codex never
  triggered a reload: the file would change on disk but the
  Monaco editor kept showing the stale buffer until the user
  manually reopened it. The adapter now translates each
  `file_change` entry into an `Edit` or `Write` tool_use chunk
  (depending on `kind`), so codex edits behave identically to
  Claude Code edits in the UI.
- **Authentication failures surface as actionable errors.** A logged
  out codex previously emitted five `stream error: Failed to refresh
  token: 401 Unauthorized; retrying N/5` lines and exited with code
  0, leaving the user staring at retry spam. The adapter now detects
  the 401 / Unauthorized / "refresh token" pattern and appends a
  clear `Codex authentication failed (401 Unauthorized). Run
  \`codex login\` in a terminal to sign in, then try again.` line
  at the end of the stream.
- **Benign codex stderr noise is filtered.** Codex 0.125 emits
  `ERROR codex_core::session: failed to record rollout items:
  thread X not found` to stderr after every successful turn, a
  known internal recorder bug that doesn't affect the model reply.
  The adapter previously fell through to "surface stderr if no
  assistant text streamed" and showed this log as a fake error
  message. A small allow-list now drops these lines while keeping
  real errors.
- **`spawn_cli` accepts an optional `stdin` parameter** so adapters
  can pipe long inputs without losing the existing Windows
  npm-wrapper-resolution path that avoids `cmd.exe`
  command-injection risk.
- **Codex model dropdown** now lists the actual ChatGPT-account
  Codex model names (`gpt-5.5`, `gpt-5.4`, `gpt-5.4-mini`,
  `gpt-5.3-codex`, `gpt-5.2`) instead of the obsolete `gpt-5` /
  `o3` / `o4-mini` entries which the API now rejects with
  `400 Bad Request: The 'X' model is not supported when using
  Codex with a ChatGPT account.`

## [0.2.7] - 2026-04-25

### Fixed

- **Macros work on read-only connections.** `havn query`, the read pool,
  and any other read-only conn no longer log "Cannot execute statement
  of type 'CREATE' … read-only" -- `register_macros` now detects
  read-only mode, registers the Python UDFs (which `create_function`
  allows), and skips the `CREATE MACRO` aliases (which the writer has
  already persisted to the catalog).
- **`@table_macro` and SQL `CREATE MACRO` work on DuckLake.** The
  previous skip was based on a wrong assumption that DuckLake rejects
  persistent `CREATE MACRO`. Both paths are re-enabled; verified that
  non-TEMP `CREATE OR REPLACE MACRO ... AS TABLE` is visible from
  sibling cursors.
- **Parallel-transform "already exists" warnings on DuckDB silenced.**
  Sibling worker connections to the same on-disk DuckDB share the UDF
  catalog; the second registration's "already exists" is now a debug
  log, not a warning, since the function is callable either way.
- **`havn version create` / `havn version list` crashed** with
  `NameError: _warehouse_exists`. Missing import in `cli/version.py`.
- **`havn snapshot create` failed on DuckLake** because the
  `_havn.snapshots` DDL bypassed `_strip_pk`, then later `INSERT OR
  REPLACE` rejected the missing PK. Routed DDL through `_strip_pk`
  and switched to delete-then-insert.
- **`havn version create` failed on DuckLake** for the same two
  reasons (`_havn.version_history` DDL + `INSERT OR REPLACE`). Both
  fixed; `_ensure_version_tables` no longer silently swallows the
  underlying error.
- **`havn version create` snapshotted DuckLake's internal catalog**
  (every `__ducklake_metadata_warehouse.ducklake_*` table). Discovery
  now filters on `table_catalog = current_database()`.
- **Auth tables and `_havn.pr_builds`** routed through `_strip_pk` so
  `--auth` and the PR review surface work against DuckLake.
- **`havn tables` CLI** filtered out the DuckLake internal catalog
  (matching the API endpoint behavior).

### Docs

- `CLAUDE.md` referenced `havn diff --all`; the actual flag is
  `--full`.

## [0.2.6] - 2026-04-25

### Added

#### Resource Manager
- Per-category budgets (transform / query / streaming / system) with memory,
  thread, and max-concurrent knobs set in `project.yml`.
- `@governed` decorator + `governed_context` async context manager that
  acquires a category slot before each DuckDB operation and releases it on
  completion. Task list, duration, rows processed, and errors tracked live.
- `GET /api/resources`, `GET /api/resources/stream` (SSE),
  `PUT /api/resources/budgets`, and `POST /api/resources/cancel/{task_id}`.

#### Consumption layer
- `POST /v1/sql` Databricks-style SQL API: sync fast path, `202 + statement_id`
  for slow queries, `GET /v1/sql/{id}/result` polling, `DELETE /v1/sql/{id}`
  cancellation. Format negotiation via `Accept`: JSON envelope, NDJSON
  streaming, or Arrow IPC.
- Embedded Arrow Flight SQL server (`flight.havn.{domain}:8815`) with Bearer
  auth. Launched with `havn flight` or the `--flight` flag on `havn serve`.
- `POST /v1/export/duckdb` -- single-file DuckDB export (works for both
  DuckDB and DuckLake backends).

#### Streaming primitives
- `POST /api/ingest/webhook/{source}` -- staged webhook receiver. Background
  `FlushWorker` moves events from the staging table into `landing.<source>`
  every 15s (configurable).
- Postgres logical-replication CDC consumer via vendored pypgoutput.
  `havn cdc` command group to start/stop/inspect.
- Scheduled HTTP polling (`APIPollConsumer`) for REST sources without
  webhooks. High-watermark tracking in `_havn.cdc_state`. `havn poll`
  command group.
- DuckLake `MaintenanceScheduler` -- flush, merge small files, checkpoint,
  and snapshot expiration on a cron.

#### Observability
- `GET /metrics` Prometheus-format endpoint. Histograms for query and
  transform duration, counters for queries/transforms/rows/streaming events,
  gauge for active tasks per category.
- `GET /health` lightweight health probe (alias of `/api/health`).
- Optional JSON log format via `HAVN_LOG_FORMAT=json` -- one JSON object per
  record with ISO-8601 timestamps and structured context from `extra={…}`.

#### Macros
- `@table_macro` decorator for Python functions returning `list[dict]`,
  callable from SQL as `SELECT * FROM my_macro(arg)`. No pyarrow
  requirement -- DuckDB's native `json_each()` streams rows.
- Macro hot-reload: editing a file in `macros/` while `havn serve` runs
  re-registers the UDF on the next query (debounced 2s).
- Monaco editor autocomplete and hover for all registered macros.

### Fixed

- **DuckLake end-to-end:** DDL rewriting, cursor catalog tagging
  (`USE warehouse` applied per cursor and via `WriteQueue.cursor()`), UDF
  GC pinning, parallel-write serialization (`max_workers=1` on DuckLake),
  single-attach safety across every route handler that previously called
  `backend.connect()` directly. `havn init --backend ducklake` followed
  by `havn serve` and a job run now works without manual intervention.
- **DuckLake catalog auto-migration:** ATTACH passes
  `AUTOMATIC_MIGRATION TRUE`, so projects created with an older DuckLake
  build keep working after the extension upgrades.
- **DuckLake DDL strip is narrower.** Function-call DEFAULTs
  (`current_timestamp`, `gen_random_uuid()`) and boolean DEFAULTs are
  supported by DuckLake; only PRIMARY KEY / UNIQUE / CHECK and
  `nextval(...)` defaults are stripped now. Metadata tables get proper
  ids and timestamps again.
- **Runs panel was empty on DuckLake.** Endpoints reading `_havn.run_log`
  used a write-queue cursor that defaulted to the `memory` catalog, so
  they were querying an empty `memory._havn`. The cursor now applies
  `USE warehouse`.
- **Job orchestration didn't log transform steps to `run_log`,** so the
  History panel only showed stand-alone `havn run` invocations. Job
  steps now write to `run_log` tagged with the pipeline's `run_id`.
- **`information_schema` is browseable** in the table tree on both
  backends (it doesn't list itself in `information_schema.tables`, so
  the API now UNIONs `duckdb_views()`).
- **`__ducklake_metadata_warehouse`** internal catalog tables no longer
  pollute the table browser (filtered to `current_database()`).
- **System schemas** (`information_schema`, `_havn`, `main`, anything
  starting with `__`) are dimmed and collapsed by default in the schema
  tree.
- **`_havn.model_state` duplicate-key error** is no longer possible:
  `INSERT OR REPLACE` on DuckDB, transactional DELETE+INSERT on DuckLake.
- **VARCHAR columns with numeric content** (IDs, phone numbers, ZIP codes)
  no longer get thousands-separator formatting; the result grid respects
  the database column type when supplied (and the query API now returns
  `column_types` to do so).
- **Result-grid header / body alignment** in virtualized rendering
  (>200 rows). The two tables share fixed column widths so headers stop
  drifting when column names are wider than data.

### Changed

- `duckdb` pinned to `>=1.5.2` (DuckLake requires it).
- Ingest, export, and notebook runs now go through the ResourceManager
  for consistent budget enforcement and visibility.
- Consumption layer adds `prometheus_client` and `pyarrow` as core
  dependencies.

### Removed

- **Resources tab** is hidden from the Observe section. It will return
  once the panel is rebuilt -- the current implementation can't scroll
  and never registers as the active tab.
