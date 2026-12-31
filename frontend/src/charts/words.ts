import type { Locale } from "./format";
import { WORDS_OF_BOTH } from "./shared";

/** The few words a chart says itself. Titles and captions come from the page. */
const WORDS = {
  ...WORDS_OF_BOTH,
  over_time: {
    nb: "{name}, {from} til {to}. Høyest er {max} ({at}).",
    en: "{name}, {from} to {to}. The highest is {max} ({at}).",
  },
  bars: { nb: "{name}. Størst er {first} med {max}.", en: "{name}. The largest is {first} with {max}." },
  several: { nb: "{name}: {series}.", en: "{name}: {series}." },
  in_shares: { nb: "{name}, andel i prosent", en: "{name}, share in per cent" },
  no_room: { nb: "Det er ikke plass til søylene her, så de er tegnet som linjer.", en: "There is no room for the columns here, so they are drawn as lines." },
  period: { nb: "Periode", en: "Period" },
  value: { nb: "Verdi", en: "Value" },
  no_number: { nb: "ingen tall", en: "no number" },
  key_press: { nb: "Trykk for å skjule eller vise. Trykk to ganger for bare denne.", en: "Press to hide or show. Press twice for this one alone." },
  no_data: { nb: "Ingen data", en: "No data" },
  none_above: { nb: "Ingen av tallene er over null, og bare de kan være deler av en helhet.", en: "None of the numbers is above zero, and only those can be parts of a whole." },
  numbers: { nb: "Tallene i diagrammet", en: "The numbers in the chart" },
  zero_to: { nb: "{from} til {to}", en: "{from} to {to}" },
  median: { nb: "Median", en: "Median" },
  middle_half: { nb: "Midterste halvdel", en: "Middle half" },
  range: { nb: "Fra og til", en: "Range" },
  against: { nb: "mot {name}", en: "vs {name}" },
  points: { nb: "{value} prosentpoeng", en: "{value} percentage points" },
  before: { nb: "perioden før", en: "previous period" },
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
  need_place: { nb: "en kolonne med steder, eller breddegrad og lengdegrad", en: "a column with places, or latitude and longitude" },
  map_coming: { nb: "Henter kartet …", en: "Getting the map…" },
  map_failed: { nb: "Kartet kunne ikke hentes. Last siden på nytt for å prøve igjen.", en: "The map could not be fetched. Load the page again to retry." },
  map_none: { nb: "Fant ingen av disse på kartet: {names}.", en: "None of these was found on the map: {names}." },
  map_apart: { nb: "{name} kan ikke legges sammen, og noen av stedene har flere tall. Velg ett tall per sted.", en: "{name} cannot be added up, and some of the places have several numbers. Choose one number for each place." },
  need_grid: { nb: "to kategorier og et tall", en: "two categories and a number" },
} satisfies Record<string, Record<Locale, string>>;

export function word(locale: Locale, id: keyof typeof WORDS, values: Record<string, string | number> = {}): string {
  return WORDS[id][locale].replace(/\{(\w+)\}/g, (all, key) => (key in values ? String(values[key]) : all));
}
