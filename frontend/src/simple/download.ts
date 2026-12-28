export { fileName, saveFile } from "../csv";
import { columnLabel } from "./strings";
import type { Locale, Table } from "./types";

/* A spreadsheet reads a file by the habits of the country it is set to: Norwegian ones split on semicolons and write decimals with a comma. */
const HABITS: Record<Locale, { between: string; decimal: string }> = { nb: { between: ";", decimal: "," }, en: { between: ",", decimal: "." } };

function field(value: unknown, { between, decimal }: { between: string; decimal: string }): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return String(value).replace(".", decimal);
  // A date that carries no time of day is written as the date alone.
  let text = String(value).replace(/^(\d{4}-\d{2}-\d{2})[ T]00:00:00(\.0+)?$/, "$1");
  // A spreadsheet runs a cell that begins like a formula.
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return text.includes(between) || /["\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** The rows as a file a spreadsheet opens, without the columns this reader may not see. */
export function tableFile(locale: Locale, table: Table): string {
  const habits = HABITS[locale];
  const at = table.columns.flatMap((c, i) => (c.hidden ? [] : [i]));
  const lines = [at.map((i) => field(columnLabel(locale, table.columns[i].name, table.columns[i].label), habits))];
  for (const row of table.rows) lines.push(at.map((i) => field(row[i], habits)));
  // The mark in front says the letters are UTF-8, which Excel otherwise guesses wrong for æ, ø and å.
  return "\uFEFF" + lines.map((l) => l.join(habits.between)).join("\r\n") + "\r\n";
}
