import { UNSIGNED_ZERO, dateFormat, decimals as shared, spanText, valueText } from "../charts/format";
import { amountsOf } from "../charts/style";
import type { ChartConfig } from "../charts/types";
import { isCode } from "../table/totals";
import { columnLabel, tr } from "./strings";
import type { Column, Locale, ReportPeriod } from "./types";

const TAG: Record<Locale, string> = { nb: "nb-NO", en: "en-GB" };

const cache = new Map<string, Intl.NumberFormat>();
function numberFormat(locale: Locale, min: number, max: number) {
  const key = `${locale}${min}${max}`;
  let f = cache.get(key);
  if (!f) cache.set(key, (f = new Intl.NumberFormat(TAG[locale], { ...UNSIGNED_ZERO, minimumFractionDigits: min, maximumFractionDigits: max })));
  return f;
}

export function isNumeric(type = ""): boolean {
  return /^(U?(TINY|SMALL|BIG|HUGE)INT|U?INTEGER|DECIMAL|DOUBLE|FLOAT|REAL)/i.test(type);
}

export const whole = (locale: Locale, v: number) => numberFormat(locale, 0, 0).format(v);

/** Whole at two decimals. A sum of floats is 100.00000000000001 as often as 100. */
const isWhole = (v: number) => Number.isInteger(Math.round(v * 100) / 100);

/** How many decimals a column of numbers needs: the same for every one of them. `whole` leaves them out where one is a thousand or more. */
export function decimals(values: unknown[], type = "DECIMAL", whole = false, from = 1000): 0 | 2 {
  if (whole && values.some((v) => typeof v !== "boolean" && v !== null && Math.abs(Number(v)) >= from)) return 0;
  return /^DECIMAL/i.test(type) || values.some((v) => typeof v === "number" && !isWhole(v)) ? 2 : 0;
}

/** An amount as a table shows it. Give `places` for a number that stands in a column with others. */
export function amount(locale: Locale, v: number, type = "DECIMAL", places: number = decimals([v], type)): string {
  return numberFormat(locale, places, places).format(v);
}

/** The same amount at sign size: whole from a thousand up. */
export function figure(locale: Locale, v: number): string {
  return figures(locale, [v])(v);
}

/** `figure` for numbers that are read together: they all get the decimals the largest one gets. */
export function figures(locale: Locale, values: number[]): (v: number) => string {
  const places = shared(values);
  return (v) => valueText(locale, v, null, places);
}

/** A change with its sign: "+4,93". */
export function signed(locale: Locale, v: number): string {
  return (v > 0 ? "+" : "") + amount(locale, v);
}

/** A figure with what it counts. Give `beside` for a number that is read together with others. */
export const measured = (locale: Locale, v: number, unit?: string | null, beside: number[] = [v]): string =>
  valueText(locale, v, unit, shared(beside, unit));

/** The unit where every cell of a table would repeat it. A percentage keeps its sign, an amount of money says it once, by the figure. */
export const cellUnit = (unit?: string | null): string | null => (unit && !/^(kr|[A-Z]{3})$/.test(unit) ? unit : null);

// Dates without an offset are calendar dates: read and written in UTC, so no
// reader's time zone can move them to the day before.
function calendarDate(v: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v);
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])) : null;
}

export function dateText(locale: Locale, v: string): string {
  const d = calendarDate(v);
  if (!d) return v;
  return dateFormat(TAG[locale], { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(d);
}

export function period(locale: Locale, v: string, grain: string | null): string {
  const d = calendarDate(v);
  if (!d) return v;
  const year = d.getUTCFullYear();
  if (grain === "year") return String(year);
  if (grain === "quarter") return tr(locale, "period.quarter", { quarter: Math.floor(d.getUTCMonth() / 3) + 1, year });
  if (grain === "month")
    return dateFormat(TAG[locale], { month: "long", year: "numeric", timeZone: "UTC" }).format(d);
  if (grain === "week") return tr(locale, "period.week", { date: dateText(locale, v) });
  return dateText(locale, v);
}

/** The period that begins on `v`, or the part of it a figure is for: a start and the day after its end. */
/** The last day before `end`, written out: what a balance at the end of a month stands at. */
export const dayBefore = (locale: Locale, end: string): string => dateText(locale, new Date(Date.parse(end.slice(0, 10)) - 86_400_000).toISOString().slice(0, 10));

export function covered(locale: Locale, v: string, grain: string | null, part: [string, string] | null | undefined): string {
  if (!part) return period(locale, v, grain);
  const [y, m] = part[0].split("-").map(Number);
  const [endYear, endMonth] = part[1].split("-").map(Number);
  // Two months are named, since "oktober til november" reads as something that goes on between them.
  if ((endYear - y) * 12 + endMonth - m === 2 && m < 12) {
    const months = [m - 1, m].map((i) => dateFormat(TAG[locale], { month: "long" }).format(new Date(y, i, 1)));
    return `${months.join(locale === "nb" ? " og " : " and ")} ${y}`;
  }
  return spanText(locale, part[0], part[1]);
}

/** A day in the running text: "27. desember", with its year unless `period` is of the same one. */
export function dayText(locale: Locale, v: string, period = ""): string {
  const d = calendarDate(v);
  if (!d) return v;
  const year = period.includes(v.slice(0, 4)) ? {} : ({ year: "numeric" } as const);
  return dateFormat(TAG[locale], { day: "numeric", month: "long", ...year, timeZone: "UTC" }).format(d);
}

/** Whether a day is the one before today, on this clock. */
export function isYesterday(day: string, now = new Date()): boolean {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  const two = (n: number) => String(n).padStart(2, "0");
  return day.slice(0, 10) === `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

/** A moment, near ones in words. */
export function when(locale: Locale, v: string | null | undefined, now = new Date()): string {
  const d = v ? new Date(v) : null;
  if (!d || isNaN(d.getTime())) return tr(locale, "when.never");
  const clock = dateFormat(TAG[locale], { hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
  const time = locale === "nb" ? clock.replace(":", ".") : clock;
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(now) - day(d)) / 86_400_000);
  if (days === 0) return tr(locale, "when.today", { time });
  if (days === 1) return tr(locale, "when.yesterday", { time });
  if (days === -1) return tr(locale, "when.tomorrow", { time });
  const date = dateFormat(TAG[locale], { day: "numeric", month: "short", year: "numeric" }).format(d);
  return tr(locale, "when.date", { date, time });
}

/** A length of time as somebody would say it: "et halvt minutt", "omtrent 3 minutter". */
export function roughly(locale: Locale, seconds: number): string {
  if (seconds < 20) return tr(locale, "time.seconds");
  if (seconds < 45) return tr(locale, "time.half");
  return tr(locale, "time.minutes", { count: Math.max(1, Math.round(seconds / 60)) });
}

/** A moment with its date written out, for what is read on another day than it is written. */
export const moment = (locale: Locale, v: string) => when(locale, v, new Date(0));

/** A figure with what it counts, the way the page writes its amounts. In thousands it says so. */
export function amountIn(locale: Locale, how: ChartConfig["amounts"], v: number, unit?: string | null): string {
  const text = amountsOf(locale, how ?? "whole", unit).value(v);
  return how === "thousand" && unit !== "%" ? `${text}\u00a0${tr(locale, "unit.thousand")}` : text;
}

/** A difference, with its sign. */
export function difference(locale: Locale, v: number): string {
  const digits = Math.abs(v) >= 1000 || Number.isInteger(v) ? 0 : 2;
  return new Intl.NumberFormat(TAG[locale], {
    signDisplay: "exceptZero",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(v);
}

/** `now` less `then`, as the two are written: a reader who takes one from the other gets the same. */
export function between(now: number, then: number): number {
  const by = Math.max(Math.abs(now), Math.abs(then)) >= 1000 ? 1 : 100;
  return (Math.round(now * by) - Math.round(then * by)) / by;
}

export function percent(locale: Locale, v: number): string {
  return new Intl.NumberFormat(TAG[locale], { style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 1 }).format(v / 100);
}

/** A report's period: "november 2026", "4. kvartal 2026", "januar til november 2026", "2026". */
export function span(locale: Locale, p: ReportPeriod): string {
  if (p.kind !== "ytd") return period(locale, p.start, p.kind);
  const end = calendarDate(p.end);
  if (!end) return p.start;
  const months = end.getUTCMonth() || 12;
  if (months === 12) return period(locale, p.start, "year");
  if (months === 1) return period(locale, p.start, "month");
  const from = dateFormat(TAG[locale], { month: "long", timeZone: "UTC" }).format(calendarDate(p.start)!);
  const last = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth() - 1, 1)).toISOString();
  return tr(locale, "period.span", { from, to: period(locale, last, "month") });
}

/** The months from `start` up to, not including, `end`: "november og desember 2026". */
export function monthsIn(locale: Locale, { start, end }: { start: string; end: string }): string {
  const last = `${new Date(Date.parse(`${end.slice(0, 10)}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 7)}-01`;
  if (last <= start.slice(0, 10)) return period(locale, start, "month");
  const sameYear = last.slice(0, 4) === start.slice(0, 4);
  const from = sameYear ? period(locale, start, "month").split(" ")[0] : period(locale, start, "month");
  const next = Number(last.slice(5, 7)) - Number(start.slice(5, 7)) === 1 && sameYear;
  return tr(locale, next ? "period.pair" : "period.span", { from, to: period(locale, last, "month") });
}

/** The month a stretch of time ends in; `end` is the day after it. */
export function lastMonth(locale: Locale, end: string): string {
  const d = new Date(Date.parse(`${end.slice(0, 10)}T00:00:00Z`) - 86_400_000);
  return dateFormat(TAG[locale], { month: "long", timeZone: "UTC" }).format(d);
}

const GRAINS = ["day", "week", "month", "quarter", "year"];

/** The number a name begins with when it is there to sort by; the server says which columns have it. */
const SORTING = /^\d{1,2}[.:)]?\s+(?=[^\d\s])/;

/** One table cell in words. */
/** A Norwegian organisation number is written in threes, whoever sent it. */
const COMPANY = /^(org|organi[sz]a[st]jon|organi[sz]ation)s?_?(nr|nummer|number|no|id)$/i;
const NINE = /^([89]\d\d) ?(\d{3}) ?(\d{3})$/;

export function cell(locale: Locale, v: unknown, column: Column, places?: number, thousands = false): string {
  if (v === null || v === undefined) return "";
  if (COMPANY.test(column.name) && NINE.test(String(v))) return String(v).replace(NINE, "$1 $2 $3");
  if (typeof v === "boolean") return tr(locale, v ? "value.yes" : "value.no");
  if (typeof v === "number") return isCode(column.name, [v]) ? String(v) : amount(locale, thousands ? v / 1000 : v, column.type, places);
  // DuckDB sends decimals as text, so as not to round them.
  if (typeof v === "string" && isNumeric(column.type) && v.trim() && v.length < 17 && Number.isFinite(Number(v))) return cell(locale, Number(v), column, places, thousands);
  const text = column.numbered ? String(v).replace(SORTING, "") : (column.names?.[String(v)] ?? String(v));
  if (/^(DATE|TIMESTAMP)/i.test(column.type ?? "")) {
    const name = column.name.toLowerCase();
    return GRAINS.includes(name) ? period(locale, text, name) : dateText(locale, text);
  }
  return text;
}

/** The name of a column, with the currency where it holds amounts and does not say so itself. */
export function headingOf(locale: Locale, { name, label, unit }: Column): string {
  const said = columnLabel(locale, name, label);
  return unit && !new RegExp(`\\b${unit}\\b`, "i").test(said) ? `${said} (${unit})` : said;
}

/** The name of an answer with the stretch of time its numbers are of: "Varene dere taper penger på, i år". */
export const over = (title: string, time?: string | null) => (time ? `${title}, ${time.charAt(0).toLowerCase()}${time.slice(1)}` : title);

export const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
