import type { Locale } from "./format";

/** The few words a chart says itself. Titles and captions come from the page. */
const WORDS = {
  over_time: {
    nb: "{name}, {from} til {to}. Høyest er {max} ({at}).",
    en: "{name}, {from} to {to}. The highest is {max} ({at}).",
  },
  bars: { nb: "{name}. Størst er {first} med {max}.", en: "{name}. The largest is {first} with {max}." },
  period: { nb: "Periode", en: "Period" },
  value: { nb: "Verdi", en: "Value" },
  no_number: { nb: "ingen tall", en: "no number" },
  no_data: { nb: "Ingen data", en: "No data" },
  other: { nb: "Andre", en: "Other" },
  none: { nb: "tom", en: "empty" },
  total: { nb: "Sum", en: "Total" },
  count: { nb: "Antall", en: "Count" },
  numbers: { nb: "Tallene i diagrammet", en: "The numbers in the chart" },
  more_rows: { nb: "{shown} av {total} rader er tegnet.", en: "{shown} of {total} rows are drawn." },
} satisfies Record<string, Record<Locale, string>>;

export function word(locale: Locale, id: keyof typeof WORDS, values: Record<string, string | number> = {}): string {
  return WORDS[id][locale].replace(/\{(\w+)\}/g, (all, key) => (key in values ? String(values[key]) : all));
}
