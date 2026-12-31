import { $locale } from "../words";
import { TYPE_NUMBER, TYPE_DATE, TYPE_BOOL } from "./columnTypes";
import { textOf } from "../charts/columns";
import { periodText } from "../charts/format";
import { EMPTY, optionText } from "../filters/words";

/* ───────────────────────── type helpers ───────────────────────── */

export function compareValues(a, b) {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  const numA = Number(a);
  const numB = Number(b);
  if (!isNaN(numA) && !isNaN(numB) && numA !== numB) return numA - numB;
  return String(a).localeCompare(String(b), undefined, { numeric: true });
}

/* ───────────────── formatting helpers ───────────────── */

const dateFmt = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const dateFmtShort = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" });

const MIDNIGHT = /^\d{4}-\d{2}-\d{2}(?:[T ]00:00(?::00(?:\.0+)?)?)?$/;
const padded = [0, 1, 2].map((n) => new Intl.NumberFormat(undefined, { minimumFractionDigits: n, maximumFractionDigits: 6 }));
const rounded = Object.fromEntries([2, 4].map((n) => [n, new Intl.NumberFormat(undefined, { minimumFractionDigits: n, maximumFractionDigits: n })]));

/**
 * How the values of a column are written, the same for each: amounts keep their
 * one or two decimals where one of them has any, and a column of days has no clock.
 */
export function columnStyle(values, colType) {
  if (colType === TYPE_DATE) return { days: values.every((v) => v === null || v === undefined || MIDNIGHT.test(String(v))) };
  if (colType !== TYPE_NUMBER) return {};
  let digits = 0;
  for (const v of values) {
    const at = String(v ?? "").indexOf(".");
    const n = at < 0 ? 0 : String(v).length - at - 1;
    if (n > digits) digits = n;
    if (digits > 2) return {};
  }
  return { digits };
}

const inNorwegian = $locale() === "nb" || /^(nb|nn|no)\b/.test(new Intl.DateTimeFormat().resolvedOptions().locale);

/** The language a table writes its cells in. */
export const cellLocale = inNorwegian ? "nb" : "en";

/**
 * How a column is written for somebody who reads a report: at most two
 * decimals, or four for shares below one, and a month as "March 2026".
 * `grain` is the period the column holds, when it is one.
 */
export function reportStyle(values, colType, grain) {
  const style = columnStyle(values, colType);
  if (colType === TYPE_DATE && style.days && grain) return { ...style, grain };
  if (colType === TYPE_BOOL) return { write: (v) => textOf(v === null ? v : String(v).toLowerCase() === "true" || String(v) === "1", cellLocale) };
  if (colType !== TYPE_NUMBER || style.digits !== undefined) return style;
  return { digits: 2, most: values.some((v) => Math.abs(Number(v)) >= 1) ? 2 : 4 };
}

/**
 * What stands where a report has no value: a word where it is one of the names the numbers are of, as in the charts.
 * `named` when the first column is one, also where the names are numbers.
 */
export const missingText = (colTypes, i, named) => ((named && !i) || i < colTypes.indexOf(TYPE_NUMBER) ? optionText(cellLocale, EMPTY) : "\u2013");

/** A number or its text, in the reader's way of writing them, or the way `write` has. Text holds more digits than a number can. */
export const formatNumber = (value, { digits = 0, most, write } = {}) =>
  write?.(value) || (most ? rounded[most] : padded[digits]).format(typeof value === "string" ? value.trim() : value);

export function formatCell(value, colType, style) {
  if (value === null || value === undefined) return null;
  const asked = style?.write?.(value);
  if (asked) return asked;
  if (colType === TYPE_NUMBER && String(value).trim() !== "" && !isNaN(Number(value))) return formatNumber(value, style);
  if (colType === TYPE_DATE) {
    const s = String(value);
    if (style?.grain) return periodText(inNorwegian ? "nb" : "en", s, style.grain);
    // A day is a day wherever it is read: without a time it would be midnight in Greenwich, and the day before in America.
    const day = !/[T ]/.test(s) || style?.days;
    const d = new Date(day && MIDNIGHT.test(s) ? `${s.slice(0, 10)}T00:00:00` : value);
    if (!isNaN(d.getTime())) return (day ? dateFmtShort : dateFmt).format(d);
  }
  if (colType === TYPE_BOOL) {
    const s = String(value).toLowerCase();
    return s === "true" || s === "1" ? "true" : "false";
  }
  return String(value);
}
