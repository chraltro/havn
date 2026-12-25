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
    nb: "er koblet til: {tables} tabeller, {rows} rader, hentet {when}.",
    en: "is connected: {tables} tables, {rows} rows, loaded {when}.",
  },
  "home.source_one": {
    nb: "er koblet til: {rows} rader, hentet {when}.",
    en: "is connected: {rows} rows, loaded {when}.",
  },
  "home.source_never": { nb: "er koblet til, men ikke hentet ennå.", en: "is connected, but not loaded yet." },
  "home.source_failed": { nb: "ble ikke hentet sist. Forsøkt {when}.", en: "did not load last time. Tried {when}." },
  "home.sources_link": { nb: "Se kilder og synlighet", en: "See sources and visibility" },
  "home.open_new_source": { nb: "Du holdt på å koble til en datakilde", en: "You were connecting a data source" },
  "home.open_new_question": { nb: "Du holdt på med et spørsmål", en: "You were working on a question" },
  "home.open_remove_source": { nb: "Du holdt på å koble fra en datakilde", en: "You were disconnecting a data source" },
  "home.unreadable": {
    nb: "Svaret kunne ikke leses. Åpne det for å se hvorfor.",
    en: "The answer could not be read. Open it to see why.",
  },
  "home.no_figure": { nb: "Åpne svaret for å se radene.", en: "Open the answer to see the rows." },
  "home.built": { nb: "Sist bygget {when}.", en: "Last built {when}." },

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
  "sources.rows": { nb: "{tables} tabeller, {rows} rader", en: "{tables} tables, {rows} rows" },
  "sources.rows_one": { nb: "{rows} rader", en: "{rows} rows" },
  "sources.loaded": { nb: "Hentet {when}", en: "Loaded {when}" },
  "sources.failed": { nb: "Siste henting feilet {when}", en: "The last load failed {when}" },
  "sources.test_server": { nb: "Testserver, ikke {source}", en: "Test server, not {source}" },
  "sources.never": { nb: "Ikke hentet ennå", en: "Not loaded yet" },
  "sources.columns": { nb: "Velg hva språkmodellen får se", en: "Choose what the language model may see" },
  "sources.replace": { nb: "Last opp ny fil", en: "Upload a new file" },
  "sources.replace_named": { nb: "Last opp ny fil for {source}", en: "Upload a new file for {source}" },
  "sources.remove": { nb: "Koble fra", en: "Disconnect" },
  "sources.remove_named": { nb: "Koble fra {source}", en: "Disconnect {source}" },
  "sources.columns_title": { nb: "Hva får språkmodellen se fra {source}?", en: "What may the language model see from {source}?" },
  "sources.save": { nb: "Lagre valgene", en: "Save the choices" },
  "sources.saved": { nb: "Valgene er lagret.", en: "The choices are saved." },
  "sources.loose_title": { nb: "Andre tabeller", en: "Other tables" },
  "sources.loose_text": {
    nb: "Disse er lagt inn utenfor denne visningen. Språkmodellen ser bare kolonnene noen har valgt å vise.",
    en: "These were loaded outside this view. The language model only sees the columns someone has chosen to show.",
  },
  "sources.loose_undecided": { nb: "{undecided} av {columns} kolonner er ikke vurdert og er skjult", en: "{undecided} of {columns} columns have no choice yet and are hidden" },
  "sources.loose_decided": { nb: "Alle {columns} kolonner er vurdert", en: "All {columns} columns have been decided" },
  "sources.columns_named": { nb: "Velg hva språkmodellen får se i {source}", en: "Choose what the language model may see in {source}" },
  "ask.undecided": {
    nb: "Språkmodellen vet ikke hva som står i kolonner ingen har vurdert. Det gjelder {tables}.",
    en: "The language model does not know what is in columns nobody has decided on. That goes for {tables}.",
  },
  "ask.and_more": { nb: "{tables} og {more} til", en: "{tables} and {more} more" },
  "sources.back": { nb: "Til datakildene", en: "Go to the data sources" },

  "step.of": { nb: "{index} av {total}", en: "{index} of {total}" },
  "choice.other": { nb: "Med egne ord", en: "In your own words" },
  "field.optional": { nb: "kan stå tomt", en: "can be left empty" },
  "file.choose": { nb: "Velg fil", en: "Choose a file" },
  "file.change": { nb: "Bytt fil", en: "Change file" },
  "file.none": { nb: "Ingen fil valgt", en: "No file chosen" },
  "file.sending": { nb: "Laster opp {name}", en: "Uploading {name}" },
  "file.failed": { nb: "Filen kom ikke fram. Velg den på nytt.", en: "The file did not arrive. Choose it again." },
  "file.too_big": { nb: "Filen er for stor. Grensen er {megabytes} MB.", en: "The file is too big. The limit is {megabytes} MB." },
  "file.sheet": { nb: "Ark", en: "Sheet" },
  "file.header": { nb: "Overskriftene står i", en: "The headers are in" },
  "file.columns": { nb: "Hva inneholder kolonnene?", en: "What do the columns hold?" },
  "file.kind_of": { nb: "Innhold i {column}", en: "Content of {column}" },
  "file.not_numbers": { nb: "{count} av {total} rader har noe som ikke er tall her. De cellene blir tomme.", en: "{count} of {total} rows have something else than a number here. Those cells will be empty." },
  "file.not_dates": { nb: "{count} av {total} rader har noe som ikke er en dato her. De cellene blir tomme.", en: "{count} of {total} rows have something else than a date here. Those cells will be empty." },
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
  "columns.table_rows": { nb: "{rows} rader", en: "{rows} rows" },

  "plan.steps": { nb: "Fremgangsmåte", en: "Method" },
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
  "drill.chain_rows": { nb: "{rows} rader", en: "{rows} rows" },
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
  "count.customer_name": { nb: "{count} kunder.", en: "{count} customers." },
  "count.other": { nb: "{count} rader.", en: "{count} rows." },
} satisfies Record<string, Record<Locale, string>>;

export type StringId = keyof typeof STRINGS;

export function tr(locale: Locale, id: StringId, values?: Record<string, string | number>): string {
  const text: string = STRINGS[id][locale];
  return values ? text.replace(/\{(\w+)\}/g, (whole, key) => (key in values ? String(values[key]) : whole)) : text;
}

/** A column's name in words: the answer's own word for it, else a known one translated, else the name as written. */
export function columnLabel(locale: Locale, name: string, label?: string): string {
  if (label) return label;
  const id = `column.${name.toLowerCase()}`;
  if (id in STRINGS) return tr(locale, id as StringId);
  const words = name.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
