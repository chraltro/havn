import type { Locale } from "../simple/types";
import { periodText } from "../charts/format";

/** A filter of a dashboard, as both views have it. */
export interface PageFilter {
  id: string;
  label?: string;
  type: string;
  column: string;
  placeholder?: string;
  /** How it is drawn: a list that opens, a button for each, an open list, or a range with two handles. */
  shown?: string;
}

/** What a filter can be set to: the values of a list, or how far a range goes. */
export interface Choices {
  options: string[];
  low?: string | number | null;
  high?: string | number | null;
}

const WORDS = {
  all: { nb: "Alle", en: "All" },
  search: { nb: "Søk", en: "Search" },
  from: { nb: "Fra", en: "From" },
  to: { nb: "Til", en: "To" },
  yes: { nb: "Ja", en: "Yes" },
  no: { nb: "Nei", en: "No" },
  failed: { nb: "Valgene kunne ikke hentes.", en: "The choices could not be read." },
  none: { nb: "Ingen treff", en: "No matches" },
  empty: { nb: "tom", en: "empty" },
  hidden: { nb: "Skjult for deg", en: "Hidden from you" },
  gone: { nb: "Dette filteret finnes ikke lenger.", en: "This filter is not there any more." },
  everything: { nb: "Hele perioden", en: "All dates" },
  last_7: { nb: "Siste 7 dager", en: "Last 7 days" },
  last_30: { nb: "Siste 30 dager", en: "Last 30 days" },
  this_month: { nb: "Denne måneden", en: "This month" },
  this_quarter: { nb: "Dette kvartalet", en: "This quarter" },
  this_year: { nb: "I år", en: "This year" },
  span: { nb: "{from} til {to}", en: "{from} to {to}" },
  since: { nb: "Fra {from}", en: "From {from}" },
  until: { nb: "Til {to}", en: "Up to {to}" },
} as const;
export type FilterWord = keyof typeof WORDS;

export const say = (locale: Locale, word: FilterWord, vars: Record<string, string> = {}): string =>
  WORDS[word][locale].replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");

/** The dates that move with the days, as the server reads them too. */
export const RELATIVE = ["last_7", "last_30", "this_month", "this_quarter", "this_year"] as const;

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function relativeDates(name: (typeof RELATIVE)[number], today = new Date()): { from: string; to: string } {
  const [y, m, d] = [today.getFullYear(), today.getMonth(), today.getDate()];
  const from = { last_7: new Date(y, m, d - 7), last_30: new Date(y, m, d - 30), this_month: new Date(y, m, 1), this_quarter: new Date(y, Math.floor(m / 3) * 3, 1), this_year: new Date(y, 0, 1) }[name];
  return { from: iso(from), to: iso(today) };
}

/** The ways a filter of a type can be drawn, the usual one first. */
export function waysOf(type: string): string[] {
  if (type === "dropdown" || type === "multi_select") return ["menu", "buttons", "list"];
  if (type === "date_range") return ["menu", "buttons", "slider"];
  if (type === "number_range") return ["menu", "slider"];
  return ["menu"];
}

/** The way it is drawn: the one chosen, when the type can be drawn so. */
export const shownAs = (f: PageFilter): string => (waysOf(f.type).includes(f.shown ?? "") ? f.shown! : "menu");

export const isSet = (value: unknown): boolean =>
  !(value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length));

export const numberText = (locale: Locale, n: number): string => n.toLocaleString(locale === "nb" ? "nb-NO" : "en-GB");

/** What a list is set to for the rows without a value, as the server has it in dashboards/queries.py. */
export const EMPTY = "\u2205";

/** A value to choose, to read. The values come as text, also those of a column of yes and no. */
/** The value of a mark that was pressed, null for the one of the rows without a value. */
export const pressedText = (locale: Locale, value: unknown): string => optionText(locale, value === null ? EMPTY : String(value));

export const optionText = (locale: Locale, value: string): string => (value === EMPTY ? say(locale, "empty") : /^true$/i.test(value) ? say(locale, "yes") : /^false$/i.test(value) ? say(locale, "no") : value);

/** What a filter is set to, to read. */
export function valueText(locale: Locale, value: unknown): string {
  if (!isSet(value)) return say(locale, "all");
  if (Array.isArray(value)) return value.map((v) => optionText(locale, String(v))).join(", ");
  if (typeof value !== "object") return optionText(locale, String(value));
  const range = value as { from?: string | null; to?: string | null; min?: number | null; max?: number | null };
  const date = (d?: string | null) => (d ? periodText(locale, d, "day") : "");
  const number = (n?: number | null) => (n === null || n === undefined ? "" : numberText(locale, n));
  const [from, to] = "min" in range || "max" in range ? [number(range.min), number(range.max)] : [date(range.from), date(range.to)];
  return from && to ? say(locale, "span", { from, to }) : from ? say(locale, "since", { from }) : to ? say(locale, "until", { to }) : say(locale, "all");
}
