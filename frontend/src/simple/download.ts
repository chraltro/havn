export { fileName, saveFile } from "../csv";
import { fileName } from "../csv";
import { dateText, decimals, period } from "./format";
import { columnLabel, tr } from "./strings";
import type { Headline, Locale, Table } from "./types";

/* A spreadsheet reads a file by the habits of the country it is set to: Norwegian ones split on semicolons and write decimals with a comma. */
const HABITS: Record<Locale, { between: string; decimal: string }> = { nb: { between: ";", decimal: "," }, en: { between: ",", decimal: "." } };

function field(value: unknown, { between, decimal }: { between: string; decimal: string }, places = 0): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") {
    // The numbers of a column end at the same place, and none of them loses a decimal it has.
    const text = String(value);
    return (/^-?\d+(\.\d+)?$/.test(text) && (text.split(".")[1] ?? "").length < places ? value.toFixed(places) : text).replace(".", decimal);
  }
  // A date that carries no time of day is written as the date alone.
  let text = String(value).replace(/^(\d{4}-\d{2}-\d{2})[ T]00:00:00(\.0+)?$/, "$1");
  // A spreadsheet runs a cell that begins like a formula.
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return text.includes(between) || /["\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** Columns that hold the first day of a stretch of time, which is written by its name. */
const STEPS = ["month", "quarter", "year"];

/** What the numbers are of: the first and the last of their periods, or the one they stand at. */
export function covers(locale: Locale, table: Table, headline?: Headline | null): string {
  if (!headline) return "";
  const { grain, as_of } = headline;
  const at = grain ? table.columns.findIndex((c) => c.name === grain) : -1;
  const days = at < 0 ? [] : table.rows.map((row) => row[at]).filter((v): v is string => typeof v === "string").sort();
  const said = (day: string) => period(locale, day, grain);
  if (days.length) {
    const [first, last] = [said(days[0]), said(days[days.length - 1])];
    return first === last ? first : tr(locale, "download.between", { first, last });
  }
  if (headline.period) return said(headline.period);
  return as_of ? tr(locale, "report.as_of", { when: dateText(locale, as_of) }) : "";
}

/** The file's name without its ending: what it is, for when and whose, each said once. */
export function wholeName(title: string, ...more: (string | null | undefined)[]): string {
  const has = (whole: string, part: string) => whole.toLowerCase().includes(part.toLowerCase());
  return more.reduce<string>((name, part) => (part && !has(name, part) ? `${name}, ${part}` : name), title);
}

export const fileNameOf = (title: string, ...more: (string | null | undefined)[]): string => fileName(wholeName(title, ...more));

/** The rows as a file a spreadsheet opens, without the columns this reader may not see. */
export function tableFile(locale: Locale, table: Table): string {
  const habits = HABITS[locale];
  const at = table.columns.flatMap((c, i) => (c.hidden ? [] : [i]));
  const lines = [at.map((i) => field(columnLabel(locale, table.columns[i].name, table.columns[i].label), habits))];
  const places = table.columns.map((c, i) => decimals(table.rows.map((r) => r[i]), c));
  const steps = table.columns.map((c) => (STEPS.includes(c.name) ? c.name : null));
  for (const row of table.rows) lines.push(at.map((i) => (steps[i] && /^\d{4}-\d{2}-01( 00:00:00.*)?$/.test(String(row[i])) ? field(period(locale, row[i], steps[i]), habits) : field(row[i], habits, places[i]))));
  // The mark in front says the letters are UTF-8, which Excel otherwise guesses wrong for æ, ø and å.
  return "\uFEFF" + lines.map((l) => l.join(habits.between)).join("\r\n") + "\r\n";
}
