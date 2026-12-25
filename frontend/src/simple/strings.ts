/* Every string the client itself shows. Step text comes finished from the server. */
import type { Locale } from "./types";

export const STRINGS = {
  "nav.home": { nb: "Forsiden", en: "First page" },
  "nav.engineer": { nb: "Ingeniørvisning", en: "Engineer view" },
  "action.connect": { nb: "Koble til en datakilde", en: "Connect a data source" },
  "action.ask": { nb: "Still et nytt spørsmål", en: "Ask a new question" },
  "action.home": { nb: "Til forsiden", en: "Go to the first page" },
  "action.retry": { nb: "Prøv igjen", en: "Try again" },
  "action.cancel": { nb: "Avbryt", en: "Cancel" },
  "action.close": { nb: "Lukk", en: "Close" },
  "action.reload": { nb: "Last siden på nytt", en: "Reload the page" },
  "action.resume": { nb: "Fortsett", en: "Continue" },
  "action.discard": { nb: "Forkast", en: "Discard" },
  "action.keep": { nb: "Behold som det er", en: "Keep it as it is" },

  "state.loading": { nb: "Henter siden", en: "Loading the page" },
  "state.sending": { nb: "Lagrer svaret", en: "Saving your answer" },
  "state.offline": {
    nb: "Fikk ikke kontakt med serveren. Det du har skrevet, står her fortsatt.",
    en: "Could not reach the server. What you typed is still here.",
  },
  "state.load_failed_title": { nb: "Siden ble ikke hentet", en: "The page did not load" },
  "state.load_failed": {
    nb: "Siden kunne ikke hentes. Sjekk at serveren kjører, og prøv igjen.",
    en: "The page could not be loaded. Check that the server is running, and try again.",
  },
  "state.off_title": { nb: "Den enkle visningen er slått av", en: "The simple view is turned off" },
  "state.off_text": {
    nb: "Sett simple_view.enabled til true i project.yml for å bruke den.",
    en: "Set simple_view.enabled to true in project.yml to use it.",
  },
  "state.missing_title": { nb: "Denne siden finnes ikke", en: "This page does not exist" },
  "state.missing_text": {
    nb: "Adressen er feil, eller det den pekte på, er slettet.",
    en: "The address is wrong, or what it pointed to has been deleted.",
  },
  "state.gone_text": {
    nb: "Økten er slettet eller tilhører noen andre. Start på nytt fra forsiden.",
    en: "The session was deleted or belongs to someone else. Start again from the first page.",
  },
  "state.refused_title": { nb: "Du mangler tilgang", en: "You do not have access" },
  "state.unknown_title": { nb: "Dette steget kan ikke vises", en: "This step cannot be shown" },
  "state.unknown_text": {
    nb: "Serveren sendte et steg denne siden ikke kjenner ({component}). Serveren er trolig oppdatert etter at siden ble åpnet.",
    en: "The server sent a step this page does not know ({component}). The server was probably updated after the page was opened.",
  },

  "home.title": { nb: "Svar", en: "Answers" },
  "home.empty": { nb: "Ingen data er koblet til ennå.", en: "No data is connected yet." },
  "home.no_answers": { nb: "Dataene er klare", en: "The data is ready" },
  "home.no_answers_text": {
    nb: "Still det første spørsmålet, så legger tallet seg her.",
    en: "Ask the first question, and the number will stand here.",
  },
  "home.source": {
    nb: "er koblet til: {tables|tabell|tabeller}, {rows|rad|rader}, hentet {when}.",
    en: "is connected: {tables|table|tables}, {rows|row|rows}, loaded {when}.",
  },
  "home.source_never": { nb: "er koblet til, men ikke hentet ennå.", en: "is connected, but not loaded yet." },
  "home.source_failed": { nb: "ble ikke hentet sist. Forsøkt {when}.", en: "did not load last time. Tried {when}." },
  "home.sources_link": { nb: "Se kilder og synlighet", en: "See sources and visibility" },
  "home.open_new_source": { nb: "Du holdt på å koble til en datakilde", en: "You were connecting a data source" },
  "home.open_new_question": { nb: "Du holdt på med et spørsmål", en: "You were working on a question" },
  "home.unreadable": {
    nb: "Svaret kunne ikke leses. Åpne det for å se hvorfor.",
    en: "The answer could not be read. Open it to see why.",
  },
  "home.no_figure": { nb: "Åpne svaret for å se radene.", en: "Open the answer to see the rows." },
  "home.built": { nb: "Sist bygget {when}.", en: "Last built {when}." },

  "compare.title": { nb: "Hva som endret tallet", en: "What changed the number" },
  "compare.up": { nb: "{name} steg fra {from} i {before} til {to} i {period}.", en: "{name} rose from {from} in {before} to {to} in {period}." },
  "compare.down": { nb: "{name} falt fra {from} i {before} til {to} i {period}.", en: "{name} fell from {from} in {before} to {to} in {period}." },
  "compare.same": { nb: "{name} var {to} både i {before} og i {period}.", en: "{name} was {to} in both {before} and {period}." },
  "compare.not_up": { nb: "{name} steg ikke i {period}.", en: "{name} did not rise in {period}." },
  "compare.not_down": { nb: "{name} falt ikke i {period}.", en: "{name} did not fall in {period}." },
  "compare.it_up": { nb: "Tallet steg fra {from} i {before} til {to}.", en: "It rose from {from} in {before} to {to}." },
  "compare.it_down": { nb: "Tallet falt fra {from} i {before} til {to}.", en: "It fell from {from} in {before} to {to}." },
  "compare.it_same": { nb: "Tallet var {to} i {before} også.", en: "It was {to} in {before} too." },
  "compare.missing": {
    nb: "Dataene har ikke tall for både {before} og {period}, så endringen kan ikke regnes ut.",
    en: "The data does not have numbers for both {before} and {period}, so the change cannot be worked out.",
  },
  "compare.part": { nb: "Del av tallet", en: "Part of the number" },
  "compare.effect": { nb: "Virkning på tallet", en: "Effect on the number" },
  "compare.effect_points": { nb: "Virkning, prosentpoeng", en: "Effect, percentage points" },
  "compare.sum": { nb: "Endring i alt", en: "Whole change" },
  "compare.how": {
    nb: "Virkningen er regnet ut ved å bytte én del om gangen fra {before} til {period}.",
    en: "The effect is worked out by moving one part at a time from {before} to {period}.",
  },

  "figure.impossible": {
    nb: "Tallet vises ikke, fordi det ble umulig. Kontrollene sier hva som er galt.",
    en: "The number is not shown, because it came out as something impossible. The checks say what is wrong.",
  },
  "figure.in": { nb: "i {period}", en: "in {period}" },
  "figure.largest": { nb: "Størst er {label} med {value}.", en: "The largest is {label} with {value}." },
  "figure.previous": { nb: "{period} viste {value}.", en: "{period} showed {value}." },

  "checks.title": { nb: "Kontroller", en: "Checks" },
  "checks.agrees": { nb: "Stemmer med: {label}.", en: "Agrees with: {label}." },
  "checks.running": { nb: "Kontrolleres på nytt etter siste bygging.", en: "Being checked again after the last build." },
  "checks.stale": { nb: "Ikke kontrollert etter siste bygging.", en: "Not checked since the last build." },
  "checks.none": { nb: "Ikke kontrollert ennå.", en: "Not checked yet." },
  "check.pass": { nb: "Stemmer", en: "Agrees" },
  "check.warn": { nb: "Se på dette", en: "Look at this" },
  "check.fail": { nb: "Stemmer ikke", en: "Does not agree" },

  "answer.refresh": { nb: "Oppdater tallene", en: "Update the numbers" },
  "answer.refreshing": { nb: "Oppdaterer. Tallene under er fra forrige bygging.", en: "Updating. The numbers below are from the previous build." },
  "answer.refresh_failed": {
    nb: "Oppdateringen ble ikke fullført. Kjøringen ligger i ingeniørvisningen.",
    en: "The update did not finish. The run is in the engineer view.",
  },
  "answer.busy": { nb: "En annen kjøring pågår. Prøv igjen om litt.", en: "Another run is going on. Try again in a moment." },
  "answer.check": { nb: "Kontroller på nytt", en: "Check again" },
  "answer.delete": { nb: "Slett svaret", en: "Delete the answer" },
  "answer.delete_ask": {
    nb: "Svaret fjernes fra forsiden. Tabellene og beregningene blir liggende i ingeniørvisningen.",
    en: "The answer leaves the first page. The tables and calculations stay in the engineer view.",
  },
  "answer.how": { nb: "Slik er det regnet ut", en: "How it was calculated" },
  "answer.assumptions": { nb: "Forutsetninger", en: "Assumptions" },
  "answer.rows": { nb: "Tallene", en: "The numbers" },
  "answer.built": { nb: "Bygget {built}, data hentet {synced}.", en: "Built {built}, data loaded {synced}." },
  "answer.drill_hint": { nb: "Trykk på et tall for å se radene bak.", en: "Press a number to see the rows behind it." },

  "answer.fetching": { nb: "Kontrollerer", en: "Checking" },

  "sources.title": { nb: "Datakilder", en: "Data sources" },
  "sources.rows": { nb: "{tables|tabell|tabeller}, {rows|rad|rader}", en: "{tables|table|tables}, {rows|row|rows}" },
  "sources.loaded": { nb: "Hentet {when}", en: "Loaded {when}" },
  "sources.failed": { nb: "Siste henting feilet {when}", en: "The last load failed {when}" },
  "sources.never": { nb: "Ikke hentet ennå", en: "Not loaded yet" },
  "sources.columns": { nb: "Velg hva språkmodellen får se", en: "Choose what the language model may see" },
  "sources.columns_title": { nb: "Hva får språkmodellen se fra {source}?", en: "What may the language model see from {source}?" },
  "sources.save": { nb: "Lagre valgene", en: "Save the choices" },
  "sources.saved": { nb: "Valgene er lagret.", en: "The choices are saved." },
  "sources.back": { nb: "Til datakildene", en: "Go to the data sources" },

  "step.of": { nb: "{index} av {total}", en: "{index} of {total}" },
  "choice.other": { nb: "Med egne ord", en: "In your own words" },
  "field.optional": { nb: "kan stå tomt", en: "can be left empty" },
  "field.select": { nb: "Velg", en: "Choose" },

  "task.waiting": { nb: "Venter", en: "Waiting" },
  "task.running": { nb: "Pågår", en: "Running" },
  "task.running_for": { nb: "Pågår, {seconds} s", en: "Running, {seconds} s" },
  "task.done": { nb: "Ferdig", en: "Done" },
  "task.failed": { nb: "Feilet", en: "Failed" },

  "columns.hidden": { nb: "Skjult", en: "Hidden" },
  "columns.hidden_text": {
    nb: "Språkmodellen får navn, type, andel tomme og antall ulike verdier. Aldri selve verdiene.",
    en: "The language model gets the name, the type, the share of empty values and the number of different values. Never the values themselves.",
  },
  "columns.none_hidden": { nb: "Ingen kolonner er skjult.", en: "No columns are hidden." },
  "columns.visible": { nb: "Synlig", en: "Visible" },
  "columns.visible_text": {
    nb: "Språkmodellen kan se noen få eksempelrader. Trykk på en kolonne for å skjule den.",
    en: "The language model may see a few sample rows. Press a column to hide it.",
  },
  "columns.hide": { nb: "Skjul", en: "Hide" },
  "columns.show": { nb: "Gjør synlig", en: "Make visible" },
  "columns.hide_named": { nb: "Skjul {column} i {table}", en: "Hide {column} in {table}" },
  "columns.show_named": { nb: "Gjør synlig {column} i {table}", en: "Make visible {column} in {table}" },
  "columns.because": { nb: "I {table}. Skjult fordi: {reason}.", en: "In {table}. Hidden because: {reason}." },
  "columns.by_you": { nb: "I {table}. Skjult av deg.", en: "In {table}. Hidden by you." },
  "columns.count": { nb: "{hidden} av {total} kolonner er skjult", en: "{hidden} of {total} columns are hidden" },
  "columns.see_visible": { nb: "Se de {count} synlige", en: "See the {count} visible" },
  "columns.table_rows": { nb: "{rows|rad|rader}", en: "{rows|row|rows}" },

  "plan.steps": { nb: "Fremgangsmåte", en: "Method" },
  "plan.choices": { nb: "Du svarte", en: "You answered" },
  "plan.sources": { nb: "Leser fra", en: "Reads from" },
  "plan.columns": { nb: "Gir en tabell med", en: "Gives a table with" },
  "plan.origin_ready": { nb: "Et ferdig spørsmål, brukt som det er.", en: "A ready question, used as it is." },
  "plan.origin_built": { nb: "Skrevet av språkmodellen for dette spørsmålet.", en: "Written by the language model for this question." },
  "change.back": { nb: "Tilbake til planen", en: "Back to the plan" },
  "change.back_result": { nb: "Tilbake til svaret", en: "Back to the answer" },

  "schedule.zone": { nb: "Klokkeslett følger tidssonen {zone}.", en: "Times follow the time zone {zone}." },

  "table.hidden": { nb: "skjult for deg", en: "hidden from you" },
  "table.hidden_model": { nb: "skjult for språkmodellen", en: "hidden from the language model" },
  "table.shown": { nb: "Viser {shown} av {total} rader.", en: "Showing {shown} of {total} rows." },
  "table.more": { nb: "Vis {count} til", en: "Show {count} more" },
  "table.truncated": { nb: "Bare de første {total} radene er hentet.", en: "Only the first {total} rows were loaded." },
  "table.open": { nb: "{value}, vis radene bak", en: "{value}, show the rows behind it" },
  "table.empty": { nb: "Ingen rader.", en: "No rows." },
  "value.yes": { nb: "Ja", en: "Yes" },
  "value.no": { nb: "Nei", en: "No" },
  "value.none": { nb: "tom", en: "empty" },

  "chart.label": {
    nb: "Diagram over {name}. Høyest er {max} ({at}). Tallene står i tabellen under.",
    en: "Chart of {name}. The highest is {max} ({at}). The numbers are in the table below.",
  },

  "chart.top": { nb: "De {shown} største av {total}", en: "The {shown} largest of {total}" },
  "chart.at": { nb: "{period}: {value}", en: "{period}: {value}" },

  "drill.title": { nb: "Radene bak {value}", en: "The rows behind {value}" },
  "drill.loading": { nb: "Henter radene", en: "Loading the rows" },
  "drill.sum_same": { nb: "Radene gir {value}, det samme som tallet du trykket på.", en: "The rows give {value}, the same as the number you pressed." },
  "drill.sum_differs": { nb: "Radene gir {value}, men tallet du trykket på er {shown}.", en: "The rows give {value}, but the number you pressed is {shown}." },
  "drill.chain": { nb: "Veien fra kilden", en: "The way from the source" },
  "drill.chain_rows": { nb: "{rows|rad|rader}", en: "{rows|row|rows}" },
  "drill.failed": { nb: "Radene kunne ikke hentes.", en: "The rows could not be loaded." },

  "when.today": { nb: "i dag kl. {time}", en: "today at {time}" },
  "when.yesterday": { nb: "i går kl. {time}", en: "yesterday at {time}" },
  "when.date": { nb: "{date} kl. {time}", en: "{date} at {time}" },
  "when.never": { nb: "aldri", en: "never" },
  "period.week": { nb: "uken fra {date}", en: "the week of {date}" },
  "period.quarter": { nb: "{quarter}. kvartal {year}", en: "Q{quarter} {year}" },

  "column.day": { nb: "Dag", en: "Day" },
  "column.week": { nb: "Uke", en: "Week" },
  "column.month": { nb: "Måned", en: "Month" },
  "column.quarter": { nb: "Kvartal", en: "Quarter" },
  "column.year": { nb: "År", en: "Year" },
  "column.customer_name": { nb: "Kunde", en: "Customer" },
  "column.customer_revenue": { nb: "Omsetning", en: "Revenue" },
  "column.revenue": { nb: "Omsetning", en: "Revenue" },
  "column.monthly_revenue": { nb: "Omsetning", en: "Revenue" },
  "column.outstanding": { nb: "Utestående", en: "Outstanding" },
  "column.amount_outstanding": { nb: "Utestående", en: "Outstanding" },
  "column.invoice_number": { nb: "Fakturanummer", en: "Invoice number" },
  "column.invoice_date": { nb: "Fakturadato", en: "Invoice date" },
  "column.due_date": { nb: "Forfall", en: "Due date" },
  "column.is_credit_note": { nb: "Kreditnota", en: "Credit note" },
  "column.amount_ex_vat": { nb: "Beløp uten mva", en: "Amount excl. VAT" },
  "column.amount_inc_vat": { nb: "Beløp med mva", en: "Amount incl. VAT" },
  "count.account": { nb: "{count|konto|kontoer}.", en: "{count|account|accounts}." },
  "count.product_group": { nb: "{count|varegruppe|varegrupper}.", en: "{count|product group|product groups}." },
  "count.customer_name": { nb: "{count|kunde|kunder}.", en: "{count|customer|customers}." },
  "count.other": { nb: "{count|rad|rader}.", en: "{count|row|rows}." },

  "period.span": { nb: "{from} til {to}", en: "{from} to {to}" },
  "reports.title": { nb: "Møterapporter", en: "Meeting reports" },
  "reports.text": {
    nb: "En møterapport samler flere svar for en avsluttet periode, med kommentarene dine.",
    en: "A meeting report puts several answers together for a closed period, with your comments.",
  },
  "reports.none": { nb: "Ingen rapporter er laget ennå.", en: "No reports have been made yet." },
  "reports.none_ready": { nb: "Ingen rapporter er klargjort ennå.", en: "No reports have been prepared yet." },
  "reports.need_answer": {
    nb: "En rapport trenger minst ett lagret svar. Still et spørsmål først.",
    en: "A report needs at least one saved answer. Ask a question first.",
  },
  "reports.new": { nb: "Lag en rapport", en: "Make a report" },
  "reports.draft": { nb: "Utkast", en: "Draft" },
  "reports.changing": { nb: "Endres. Lenkene viser fortsatt den fra {when}.", en: "Being changed. Links still show the one from {when}." },
  "reports.ready": { nb: "Klargjort {when}", en: "Prepared {when}" },
  "reports.review": { nb: "Klar til gjennomgang", en: "Ready for review" },
  "reports.review_failed": {
    nb: "Klar til gjennomgang. Nye data ble ikke hentet.",
    en: "Ready for review. New data was not loaded.",
  },
  "reports.open": { nb: "Åpne", en: "Open" },
  "reports.scheduled": { nb: "Lages automatisk", en: "Made automatically" },

  "setup.new": { nb: "Ny møterapport", en: "New meeting report" },
  "setup.edit": { nb: "Endre rapporten", en: "Change the report" },
  "setup.period": { nb: "Periode", en: "Period" },
  "setup.period_help": { nb: "Bare perioder som er over, kan velges.", en: "Only periods that are over can be chosen." },
  "setup.months": { nb: "Måned", en: "Month" },
  "setup.quarters": { nb: "Kvartal", en: "Quarter" },
  "setup.years": { nb: "Hittil i året og hele år", en: "Year so far and whole years" },
  "setup.name": { nb: "Tittel", en: "Title" },
  "setup.company": { nb: "Virksomhet", en: "Company" },
  "setup.answers": { nb: "Svar i rapporten", en: "Answers in the report" },
  "setup.answers_help": { nb: "De kommer i rekkefølgen under.", en: "They come in the order below." },
  "setup.up": { nb: "Opp", en: "Up" },
  "setup.down": { nb: "Ned", en: "Down" },
  "setup.up_named": { nb: "Flytt {title} opp", en: "Move {title} up" },
  "setup.down_named": { nb: "Flytt {title} ned", en: "Move {title} down" },
  "setup.moved": { nb: "{title} er nummer {at} av {total}", en: "{title} is number {at} of {total}" },
  "setup.as_of": { nb: "Vises slik det står nå, uten periode.", en: "Shown as it stands now, without a period." },
  "setup.failed": { nb: "En kontroll av dette svaret stemmer ikke.", en: "A check of this answer does not agree." },
  "setup.pick_one": { nb: "Velg minst ett svar.", en: "Choose at least one answer." },
  "setup.create": { nb: "Lag utkastet", en: "Make the draft" },
  "setup.save": { nb: "Lagre endringene", en: "Save the changes" },

  "report.draft": { nb: "Utkast, ikke klargjort", en: "Draft, not prepared" },
  "report.draft_text": {
    nb: "Tallene leses på nytt hver gang du åpner utkastet. Det du skriver, lagres med en gang.",
    en: "The figures are read again each time you open the draft. What you write is saved at once.",
  },
  "report.prepared": { nb: "Klargjort {when}", en: "Prepared {when}" },
  "report.refresh_failed": {
    nb: "Nye data ble ikke hentet {when}. Rapporten bruker data fra {loaded}.",
    en: "New data was not loaded {when}. The report uses data from {loaded}.",
  },
  "report.refresh_failed_unknown": {
    nb: "Nye data ble ikke hentet {when}. Rapporten bruker de dataene som var der fra før.",
    en: "New data was not loaded {when}. The report uses the data that was there before.",
  },
  "report.newer": {
    nb: "Det er kommet nye tall etter at rapporten ble klargjort. Denne viser de som gjaldt da.",
    en: "New figures have arrived since the report was prepared. This one shows those that applied then.",
  },
  "report.summary": { nb: "Oppsummering", en: "Summary" },
  "report.comment": { nb: "Kommentar", en: "Comment" },
  "report.comment_to": { nb: "Kommentar til {title}", en: "Comment on {title}" },
  "report.as_of": { nb: "per {when}", en: "as of {when}" },
  "report.no_figure": { nb: "Ingen tall for {period}.", en: "No figures for {period}." },
  "report.compared": { nb: "Sammenlignet med", en: "Compared with" },
  "report.was": { nb: "Tall", en: "Figure" },
  "report.change": { nb: "Endring", en: "Change" },
  "report.percent": { nb: "Prosent", en: "Percent" },
  "report.points": { nb: "{value} prosentpoeng", en: "{value} percentage points" },
  "report.chart_month": { nb: "{name} per måned. {period} er uthevet.", en: "{name} per month. {period} is highlighted." },
  "report.chart_quarter": { nb: "{name} per kvartal. {period} er uthevet.", en: "{name} per quarter. {period} is highlighted." },
  "report.chart_year": { nb: "{name} per år. {period} er uthevet.", en: "{name} per year. {period} is highlighted." },
  "report.chart_label": {
    nb: "{name}, {from} til {to}. Høyest er {max} ({at}).",
    en: "{name}, {from} to {to}. The highest is {max} ({at}).",
  },
  "report.data_until": { nb: "Dataene går til og med {period}.", en: "The data ends with {period}." },
  "report.loaded_early": { nb: "Dataene ble hentet før perioden var over.", en: "The data was loaded before the period was over." },
  "report.by_week": {
    nb: "Svaret har ett tall per uke. Uker som starter i perioden, er regnet med.",
    en: "The answer has one figure per week. Weeks that start in the period are counted.",
  },
  "report.loaded": { nb: "Data hentet {when}.", en: "Data loaded {when}." },
  "report.built": { nb: "Beregnet {when}.", en: "Calculated {when}." },
  "report.limited": {
    nb: "Tallet er lest av en bruker med begrenset tilgang til dataene bak svaret. Det kan mangle noe.",
    en: "The figure was read by a user with limited access to the data behind the answer. Something may be missing from it.",
  },
  "report.checks": { nb: "Slik er tallet kontrollert", en: "How the figure was checked" },
  "report.checks_whole": {
    nb: "Kontrollene gjelder hele svaret, også andre perioder. Utført {when}.",
    en: "The checks cover the whole answer, other periods too. Done {when}.",
  },
  "report.not_checked": { nb: "Ikke kontrollert.", en: "Not checked." },
  "report.coarser_quarter": { nb: "Svaret har ett tall per kvartal, og ikke noe for {period}.", en: "The answer has one figure per quarter, and none for {period}." },
  "report.coarser_year": { nb: "Svaret har ett tall per år, og ikke noe for {period}.", en: "The answer has one figure per year, and none for {period}." },
  "report.hidden": { nb: "Tallet er skjult av en tilgangsregel.", en: "The figure is hidden by an access rule." },
  "report.failed": { nb: "Svaret kunne ikke leses.", en: "The answer could not be read." },
  "report.deleted": { nb: "Svaret er slettet.", en: "The answer has been deleted." },
  "report.withheld": {
    nb: "Her står det tall du ikke har tilgang til.",
    en: "There are figures here that you do not have access to.",
  },
  "report.print": { nb: "Skriv ut eller lagre som PDF", en: "Print or save as PDF" },
  "report.prepare": { nb: "Gjør klar", en: "Prepare" },
  "report.prepare_again": { nb: "Gjør klar på nytt", en: "Prepare again" },
  "report.preparing": { nb: "Klargjør", en: "Preparing" },
  "report.reading": { nb: "Leser tallene", en: "Reading the figures" },
  "report.edit": { nb: "Endre innholdet", en: "Change the contents" },
  "report.restore": { nb: "Behold den klargjorte", en: "Keep the prepared one" },
  "report.delete": { nb: "Slett rapporten", en: "Delete the report" },
  "report.delete_ask": {
    nb: "Rapporten og kommentarene slettes, og lenkene til den slutter å virke.",
    en: "The report and its comments are deleted, and its links stop working.",
  },
  "report.figures_changed": {
    nb: "Tallene har endret seg siden du åpnet rapporten. Se gjennom dem før du gjør den klar.",
    en: "The figures have changed since you opened the report. Look through them before you prepare it.",
  },
  "report.unsaved": {
    nb: "Det siste du skrev, er ikke lagret. Det prøves igjen.",
    en: "The last thing you wrote is not saved. It is being tried again.",
  },
  "report.locked": {
    nb: "Rapporten er klargjort i et annet vindu. Det siste du skrev, ble ikke med.",
    en: "The report was prepared in another window. The last thing you wrote is not in it.",
  },

  "share.title": { nb: "Del rapporten", en: "Share the report" },
  "share.text": {
    nb: "Alle som har lenken, kan lese rapporten uten å logge inn. De ser den klargjorte rapporten og ingenting annet.",
    en: "Anyone with the link can read the report without signing in. They see the prepared report and nothing else.",
  },
  "share.off": { nb: "Deling med lenke er slått av for dette arbeidsområdet.", en: "Sharing by link is turned off for this workspace." },
  "share.days": { nb: "Lenken virker i", en: "The link works for" },
  "share.day_count": { nb: "{days} dager", en: "{days} days" },
  "share.create": { nb: "Lag en lenke", en: "Make a link" },
  "share.new": { nb: "Lenken er klar. Kopier den nå, for den vises bare denne ene gangen.", en: "The link is ready. Copy it now, because it is shown only this once." },
  "share.new_label": { nb: "Ny lenke", en: "New link" },
  "share.copy": { nb: "Kopier lenken", en: "Copy the link" },
  "share.copied": { nb: "Kopiert", en: "Copied" },
  "share.links": { nb: "Lenker", en: "Links" },
  "share.link": { nb: "Lenke som slutter på {hint}", en: "Link ending in {hint}" },
  "share.active": { nb: "Virker til {date}. Antall åpninger: {count}.", en: "Works until {date}. Times opened: {count}." },
  "share.expired": { nb: "Utløpt {date}. Antall åpninger: {count}.", en: "Expired {date}. Times opened: {count}." },
  "share.revoked": { nb: "Trukket tilbake. Antall åpninger: {count}.", en: "Withdrawn. Times opened: {count}." },
  "share.revoke": { nb: "Trekk tilbake", en: "Withdraw" },
  "share.revoke_named": { nb: "Trekk tilbake lenken som slutter på {hint}", en: "Withdraw the link ending in {hint}" },

  "auto.title": { nb: "Lag den neste automatisk", en: "Make the next one automatically" },
  "auto.text": {
    nb: "Nye data hentes, og et utkast for den siste avsluttede perioden legges på forsiden.",
    en: "New data is loaded, and a draft for the last closed period is put on the first page.",
  },
  "auto.day": { nb: "Dag i måneden", en: "Day of the month" },
  "auto.hour": { nb: "Klokkeslett", en: "Time" },
  "auto.save": { nb: "Lag den automatisk", en: "Make it automatically" },
  "auto.month": { nb: "Den {day}. hver måned kl. {hour}", en: "On day {day} of every month at {hour}" },
  "auto.quarter": { nb: "Den {day}. i måneden etter hvert kvartal kl. {hour}", en: "On day {day} of the month after each quarter at {hour}" },
  "auto.next": { nb: "Neste gang {when}.", en: "Next time {when}." },
  "auto.off": { nb: "Jobben er slått av eller slettet i ingeniørvisningen.", en: "The job is turned off or deleted in the engineer view." },
  "auto.asleep": {
    nb: "Serveren starter ingen jobber av seg selv nå. Det gjør den når havn serve kjøres med --schedule.",
    en: "The server starts no jobs by itself now. It does when havn serve is run with --schedule.",
  },
  "auto.stop": { nb: "Stopp", en: "Stop" },
  "auto.stop_named": { nb: "Stopp automatisk {title}", en: "Stop making {title} automatically" },

  "shared.until": { nb: "Lenken virker til {date}.", en: "The link works until {date}." },
  "shared.missing": { nb: "Lenken finnes ikke", en: "This link does not exist" },
  "shared.missing_text": {
    nb: "Sjekk at hele lenken kom med, eller be den som sendte den, om en ny.",
    en: "Check that the whole link was copied, or ask the person who sent it for a new one.",
  },
  "shared.gone": { nb: "Lenken virker ikke lenger", en: "This link no longer works" },
  "shared.gone_text": { nb: "Be den som sendte den, om en ny.", en: "Ask the person who sent it for a new one." },
  "shared.off": { nb: "Deling med lenke er slått av", en: "Sharing by link is turned off" },
  "shared.busy": { nb: "For mange forsøk", en: "Too many attempts" },
  "shared.busy_text": { nb: "Vent et minutt og prøv igjen.", en: "Wait a minute and try again." },
} satisfies Record<string, Record<Locale, string>>;

export type StringId = keyof typeof STRINGS;

/** `{rows}` is the value; `{rows|row|rows}` is the value and the word for one or for several. */
export function tr(locale: Locale, id: StringId, values?: Record<string, string | number>): string {
  const text: string = STRINGS[id][locale];
  if (!values) return text;
  return text.replace(/\{(\w+)(?:\|([^|}]*)\|([^}]*))?\}/g, (whole, key, one, many) => {
    if (!(key in values)) return whole;
    const value = String(values[key]);
    return one === undefined ? value : `${value} ${value === "1" ? one : many}`;
  });
}

/** A column's name in words: the answer's own word for it, else a known one translated, else the name as written. */
export function columnLabel(locale: Locale, name: string, label?: string): string {
  if (label) return label;
  const id = `column.${name.toLowerCase()}`;
  if (id in STRINGS) return tr(locale, id as StringId);
  const words = name.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
