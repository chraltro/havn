import type { Locale } from "./format";

/** The few words a chart says itself. Titles and captions come from the page. */
const WORDS = {
  over_time: {
    nb: "{name}, {from} til {to}. Høyest er {max} ({at}).",
    en: "{name}, {from} to {to}. The highest is {max} ({at}).",
  },
  bars: { nb: "{name}. Størst er {first} med {max}.", en: "{name}. The largest is {first} with {max}." },
  several: { nb: "{name}: {series}.", en: "{name}: {series}." },
  others: { nb: "{count} til", en: "{count} more" },
  no_room: { nb: "Det er ikke plass til søylene her, så de er tegnet som linjer.", en: "There is no room for the columns here, so they are drawn as lines." },
  period: { nb: "Periode", en: "Period" },
  value: { nb: "Verdi", en: "Value" },
  no_number: { nb: "ingen tall", en: "no number" },
  key_press: { nb: "Trykk for å skjule eller vise. Trykk to ganger for bare denne.", en: "Press to hide or show. Press twice for this one alone." },
  no_data: { nb: "Ingen data", en: "No data" },
  none_above: { nb: "Ingen av tallene er over null, og bare de kan være deler av en helhet.", en: "None of the numbers is above zero, and only those can be parts of a whole." },
  other: { nb: "Andre", en: "Other" },
  none: { nb: "tom", en: "empty" },
  total: { nb: "Sum", en: "Total" },
  count: { nb: "Antall", en: "Count" },
  numbers: { nb: "Tallene i diagrammet", en: "The numbers in the chart" },
  left_out: { nb: "{count} negative er ikke tegnet.", en: "{count} negative left out." },
  zero_to: { nb: "{from} til {to}", en: "{from} to {to}" },
  median: { nb: "Median", en: "Median" },
  middle_half: { nb: "Midterste halvdel", en: "Middle half" },
  range: { nb: "Fra og til", en: "Range" },
  against: { nb: "mot {name}", en: "vs {name}" },
  points: { nb: "{value} prosentpoeng", en: "{value} percentage points" },
  before: { nb: "perioden før", en: "previous period" },
  beside: { nb: "{first}. I grått: {others}.", en: "{first}. In grey: {others}." },
  target: { nb: "Mål", en: "Target" },
  of_first: { nb: "Av første", en: "Of the first" },
  only: { nb: "Vis bare {name}", en: "Show only {name}" },
  close: { nb: "Lukk", en: "Close" },
  of_total: { nb: "{share} av summen", en: "{share} of the total" },
  made_of: { nb: "Dette er {name}, {count} navn:", en: "What {name} is made of, {count} names:" },
  share: { nb: "Andel", en: "Share" },
  need: { nb: "Diagrammet trenger {what}.", en: "This chart needs {what}." },
  need_number: { nb: "en kolonne med tall", en: "a column with numbers" },
  need_two: { nb: "to kolonner med tall", en: "two columns with numbers" },
  need_three: { nb: "tre kolonner med tall", en: "three columns with numbers" },
  need_flow: { nb: "tre kolonner: fra, til og verdi", en: "three columns: source, target and value" },
  need_grid: { nb: "to kategorier og et tall", en: "two categories and a number" },
  more_rows: { nb: "{shown} av {total} rader er tegnet.", en: "{shown} of {total} rows are drawn." },
} satisfies Record<string, Record<Locale, string>>;

export function word(locale: Locale, id: keyof typeof WORDS, values: Record<string, string | number> = {}): string {
  return WORDS[id][locale].replace(/\{(\w+)\}/g, (all, key) => (key in values ? String(values[key]) : all));
}
