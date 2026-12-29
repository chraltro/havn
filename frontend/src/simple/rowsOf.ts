import { cell, isNumeric } from "./format";
import { ofTable } from "../table/differences";
import { isCode } from "../table/totals";
import type { Locale, Table } from "./types";

/** By which column, and which way. Null for the table's own order. */
export type Order = { at: number; down: boolean } | null;

const bare = (text: string) => text.toLowerCase().replace(/[\s,]/g, "");

/** The rows where some cell has what is written, as it is read on the page: "1 234" and "1234" both find 1 234,50. */
export function found(locale: Locale, table: Table, rows: any[][], places: (number | undefined)[], words: string): any[][] {
  const wanted = bare(words);
  if (!wanted) return rows;
  return rows.filter((row) => table.columns.some((c, j) => bare(cell(locale, row[j], c, places[j])).includes(wanted)));
}

/** `rows` in another order. What is empty stands last whichever way it goes. */
export function sorted(locale: Locale, table: Table, rows: any[][], order: Order): any[][] {
  if (!order) return rows;
  const { at, down } = order;
  const amounts = isNumeric(table.columns[at].type);
  const words = new Intl.Collator(locale, { numeric: true, sensitivity: "base" });
  const empty = (v: unknown) => v === null || v === undefined || v === "" || (amounts && !Number.isFinite(Number(v)));
  return [...rows].sort((a, b) => {
    const [x, y] = [a[at], b[at]];
    if (empty(x) || empty(y)) return Number(empty(x)) - Number(empty(y));
    return (amounts ? Number(x) - Number(y) : words.compare(String(x), String(y))) * (down ? -1 : 1);
  });
}

/** The next order when the heading of a column is pressed: amounts begin with the largest, and the third press gives the table's own order back. */
export function pressed(table: Table, order: Order, at: number): Order {
  const first = isNumeric(table.columns[at].type);
  if (order?.at !== at) return { at, down: first };
  return order.down === first ? { at, down: !first } : null;
}

export const totalOf = (rows: any[][], at: number): number => rows.reduce((n, r) => n + (Number(r[at]) || 0), 0);

/** What stands under `rows` of a table: a sum where they add up, and with `all` of them the share of all. */
export const sumsOf = ({ columns }: Table, rows: any[][], all = true) =>
  ofTable(
    columns.map((c) => c.name),
    columns.map((c) => c.label),
    rows,
    columns.map((c, j) => isNumeric(c.type) && !c.hidden && !isCode(c.name, rows.map((r) => r[j]))),
    columns.map((c, j) => (c.adds ? totalOf(rows, j) : typeof c.total === "number" && all ? c.total : null)),
    columns.map((c) => (c.adds ? "sum" : "again")),
  );

/** The columns a table can have a sum for each value of: words or dates that come again, in two groups or more. */
export function grouping(table: Table): number[] {
  return table.columns.flatMap((c, j) => {
    if (c.hidden || c.adds || isNumeric(c.type)) return [];
    const values = new Set(table.rows.map((r) => String(r[j])));
    return values.size > 1 && values.size <= table.rows.length / 2 ? [j] : [];
  });
}

/** `rows` put together by what they have in column `by`, in the order the first of each stands. */
export function groups(table: Table, rows: any[][], by: number | null): { rows: any[][] }[] | null {
  if (by === null || by >= table.columns.length) return null;
  const found = new Map<string, any[][]>();
  for (const row of rows) {
    const key = String(row[by]);
    if (!found.has(key)) found.set(key, []);
    found.get(key)!.push(row);
  }
  return [...found.values()].map((own) => ({ rows: own }));
}

/** The name that goes with a number in column `at` of a row, such as the one of an account: the first column with words that says one thing for each number. */
export function nameBeside(locale: Locale, table: Table, row: any[], at: number): string {
  if (!/^\d+$/.test(String(row[at] ?? ""))) return "";
  const j = table.columns.findIndex((c, i) => {
    if (i === at || c.hidden || isNumeric(c.type) || !/^VARCHAR/i.test(c.type ?? "") || typeof row[i] !== "string" || /^\d+$/.test(row[i])) return false;
    const told = new Map<string, unknown>();
    return table.rows.every((r) => {
      const key = String(r[at]);
      if (!told.has(key)) told.set(key, r[i]);
      return told.get(key) === r[i];
    }) && (table.rows.length < 3 || new Set(table.rows.map((r) => r[i])).size > told.size / 2);
  });
  return j < 0 ? "" : cell(locale, row[j], table.columns[j]);
}
