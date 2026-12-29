/*
 * Numbers and dates on charts, in Norwegian and English. A date without an
 * offset is a calendar date: it is read and written in UTC, so no reader's
 * time zone can move it to the day before.
 */
import { places, rounded } from "./rounding";

export type Locale = "nb" | "en";

export const TAG: Record<Locale, string> = { nb: "nb-NO", en: "en-GB" };

const WORDS = {
  nb: { quarter: "{q}. kvartal {year}", short_quarter: "{q}. kv.", week: "uken fra {date}", to: "{from} til {to}" },
  en: { quarter: "Q{q} {year}", short_quarter: "Q{q}", week: "the week of {date}", to: "{from} to {to}" },
};

const fill = (text: string, values: Record<string, string | number>) =>
  text.replace(/\{(\w+)\}/g, (_, key) => String(values[key]));

const formats = new Map<string, Intl.NumberFormat>();

/** What rounds to nothing is 0 and not -0. The type library here does not know the word yet. */
export const UNSIGNED_ZERO = { signDisplay: "negative" } as unknown as Intl.NumberFormatOptions;

export function number(locale: Locale, v: number, options: Intl.NumberFormatOptions = {}): string {
  const key = locale + JSON.stringify(options);
  let f = formats.get(key);
  // British English writes 1.2k, 3m and US$; K, M and $ are what the rest of the page says.
  const tag = locale === "en" && (options.notation || options.currency) ? "en-US" : TAG[locale];
  if (!f) formats.set(key, (f = new Intl.NumberFormat(tag, { ...UNSIGNED_ZERO, ...options })));
  const { maximumFractionDigits: most, notation, style } = options;
  // Rounded here and not by the formatter, which reads 1.005 as a little less.
  return f.format(most === undefined || notation || style === "percent" ? v : rounded(v, most));
}

/** The decimals for numbers read together, the same for each of them (`places` in rounding.ts). */
export const decimals = (values: (number | null)[], unit?: string | null): 0 | 1 | 2 => places(values, unit);

/** Little, but more than what a sum of floats leaves behind where it should have come to nothing. */
export const isSmall = (v: number, than: number) => Math.abs(v) < than && Math.abs(v) > 1e-9;

/** A number with what it counts. Give `digits` for one that stands in a column with others. */
export function valueText(locale: Locale, v: number, unit?: string | null, digits: number = decimals([v], unit)): string {
  // "0.00" says there is nothing where there is a little.
  const text = number(locale, v, isSmall(v, 0.005) && digits < 3 ? { maximumSignificantDigits: 2, ...(Math.abs(v) < 0.0001 ? { notation: "scientific" } : {}) } : { minimumFractionDigits: digits, maximumFractionDigits: digits });
  // English sets the percent sign against the number, Norwegian apart.
  return unit ? text + (unit === "%" && locale === "en" ? "" : "\u00a0") + unit : text;
}

const SIZES = { en: ["K", "M", "B", "T"], nb: ["k", "\u00a0mill.", "\u00a0mrd.", "\u00a0bill."] };

/** A tick among others up to `top`: all of an axis are in thousands, or all in millions, with the same number of decimals. */
function sizedText(locale: Locale, v: number, step: number, top: number): string | null {
  const at = Math.min(4, Math.floor(Math.log10(top) / 3 + 1e-9));
  const size = 1000 ** at;
  const digits = [0, 1, 2, 3].find((d) => Math.abs(Math.round((step / size) * 10 ** d) - (step / size) * 10 ** d) < 1e-6);
  if (digits === undefined) return null;
  const n = v / size;
  if (Math.abs(n) < 1e-9) return "0";
  return number(locale, n, { minimumFractionDigits: digits, maximumFractionDigits: digits }) + SIZES[locale][at - 1];
}

/**
 * A tick on the value axis: short, and with decimals only where the step needs them. `whole` writes thousands out.
 * `top` is the largest number on the axis, so that all of it is written one way.
 */
export function axisText(locale: Locale, v: number, step = 0, whole = false, top = 0): string {
  if (!whole && step && top >= 1000) return sizedText(locale, v, step, top) ?? number(locale, v, { maximumFractionDigits: 0 });
  if (whole && (Math.abs(v) >= 1000 || step >= 1000)) return number(locale, v, { maximumFractionDigits: 0 });
  if (Math.abs(v) >= 1000 || step >= 1000) return number(locale, v, { notation: "compact", maximumSignificantDigits: 3 });
  if (Math.abs(v) <= 1e-9 && step < 0.0001) return "0";
  // Six noughts after the point look like nothing at all.
  if (step ? step < 0.0001 && Math.abs(v) < 0.01 : isSmall(v, 0.0001)) return number(locale, v, { notation: "scientific", maximumSignificantDigits: 3 });
  if (!step && isSmall(v, 0.01)) return number(locale, v, { maximumSignificantDigits: 2 });
  const digits = step && step < 1 ? Math.min(6, Math.ceil(-Math.log10(step) - 1e-9)) : 0;
  return number(locale, v, { minimumFractionDigits: digits, maximumFractionDigits: Math.max(digits, step ? digits : 3) });
}

export function calendarDate(v: string): Date | null {
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(v);
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +(m[3] ?? 1))) : null;
}

const dateFormats = new Map<string, Intl.DateTimeFormat>();

/** One formatter per way of writing a date: making one takes a phone longer than drawing the label it is for. */
export function dateFormat(tag: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = tag + JSON.stringify(options);
  let f = dateFormats.get(key);
  if (!f) dateFormats.set(key, (f = new Intl.DateTimeFormat(tag, options)));
  return f;
}

export const date = (locale: Locale, d: Date, options: Intl.DateTimeFormatOptions) =>
  // "Sept" is the one short month with four letters.
  dateFormat(TAG[locale], { ...options, timeZone: "UTC" }).format(d).replace(/\bSept\b/, "Sep");

/** "november 2026", "4. kvartal 2026", "2026", "3. nov. 2026". */
export function periodText(locale: Locale, v: string, grain: string | null | undefined): string {
  const d = calendarDate(v);
  if (!d) return v;
  const year = d.getUTCFullYear();
  if (grain === "year") return String(year);
  if (grain === "quarter") return fill(WORDS[locale].quarter, { q: Math.floor(d.getUTCMonth() / 3) + 1, year });
  if (grain === "month") return date(locale, d, { month: "long", year: "numeric" });
  if (grain === "hour") return `${date(locale, d, { day: "numeric", month: "short", year: "numeric" })} ${v.slice(11, 16)}`;
  const day = date(locale, d, { day: "numeric", month: "short", year: "numeric" });
  return grain === "week" ? fill(WORDS[locale].week, { date: day }) : day;
}

/** A period short enough for the axis; the year only where it is news. */
export function tickText(locale: Locale, v: string, grain: string | null | undefined, before?: string): string {
  const d = calendarDate(v);
  if (!d) return v;
  if (grain === "hour" && v.slice(0, 10) === before?.slice(0, 10)) return v.slice(11, 16);
  const newYear = v.slice(0, 4) !== before?.slice(0, 4);
  if (grain === "year") return String(d.getUTCFullYear());
  if (grain === "quarter") {
    const q = fill(WORDS[locale].short_quarter, { q: Math.floor(d.getUTCMonth() / 3) + 1 });
    return newYear ? `${q} ${d.getUTCFullYear()}` : q;
  }
  const year = newYear ? ({ year: "numeric" } as const) : {};
  if (grain === "month" && locale === "nb") {
    // "jan." beside "mars" and "mai" is three ways of being short.
    const name = date(locale, d, { month: "long" }).slice(0, 3);
    return newYear ? `${name} ${d.getUTCFullYear()}` : name;
  }
  return date(locale, d, { ...(grain === "month" ? {} : { day: "numeric" }), month: "short", ...year });
}

const SPELLED: Record<string, (l: Locale, d: Date) => string> = {
  YYYY: (_, d) => String(d.getUTCFullYear()),
  YY: (_, d) => String(d.getUTCFullYear()).slice(-2),
  MMMM: (l, d) => date(l, d, { month: "long" }),
  MMM: (l, d) => date(l, d, { month: "short" }).replace(/\.$/, ""),
  MM: (_, d) => String(d.getUTCMonth() + 1).padStart(2, "0"),
  M: (_, d) => String(d.getUTCMonth() + 1),
  DD: (_, d) => String(d.getUTCDate()).padStart(2, "0"),
  D: (_, d) => String(d.getUTCDate()),
  Q: (_, d) => String(Math.floor(d.getUTCMonth() / 3) + 1),
};

/** A date the way a page has spelled it: "DD.MM.YYYY", "MMMM YYYY". What stands in quotes is written as it is. */
export const spelledDate = (locale: Locale, d: Date, pattern: string): string =>
  pattern.replace(/"([^"]*)"|YYYY|YY|M{1,4}|DD?|Q/g, (part, quoted) => quoted ?? SPELLED[part](locale, d));

/** From `start` up to, not including, `end`: "2026", "november 2026", "januar til november 2026". */
export function spanText(locale: Locale, start: string, end: string): string {
  const from = calendarDate(start);
  const past = calendarDate(end);
  if (!from || !past) return start;
  const last = new Date(past.getTime() - 86_400_000);
  const long = { month: "long", year: "numeric" } as const;
  const sameYear = from.getUTCFullYear() === last.getUTCFullYear();
  const wholeMonths = from.getUTCDate() === 1 && past.getUTCDate() === 1;
  if (!wholeMonths) {
    const day = { day: "numeric", month: "short", year: "numeric" } as const;
    return from >= last ? date(locale, from, day) : fill(WORDS[locale].to, { from: date(locale, from, day), to: date(locale, last, day) });
  }
  if (sameYear && from.getUTCMonth() === last.getUTCMonth()) return date(locale, from, long);
  if (from.getUTCMonth() === 0 && last.getUTCMonth() === 11)
    return sameYear ? String(from.getUTCFullYear()) : fill(WORDS[locale].to, { from: from.getUTCFullYear(), to: last.getUTCFullYear() });
  return fill(WORDS[locale].to, { from: date(locale, from, sameYear ? { month: "long" } : long), to: date(locale, last, long) });
}
