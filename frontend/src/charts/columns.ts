import { calendarDate, date, periodText, tickText, type Locale } from "./format";
import { word } from "./words";
import type { Cell, ChartConfig, ChartType, Row } from "./types";

/** The number in a cell, or null. DuckDB sends decimals as text. */
export function numberIn(v: Cell): number | null {
  if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

const isDate = (v: Cell) => typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v);

export interface Column {
  name: string;
  index: number;
  isNumeric: boolean;
  isTemporal: boolean;
  isText: boolean;
  uniqueValues: number;
}

/** What each column holds, from the first hundred rows. */
export function analyzeColumns(columns: string[], rows: Row[]): Column[] {
  const sample = rows.slice(0, 100);
  return columns.map((name, index) => {
    const known = sample.map((r) => r[index]).filter((v) => v !== null && v !== undefined && v !== "");
    const most = known.length * 0.7;
    const isNumeric = known.length > 0 && known.filter((v) => numberIn(typeof v === "string" ? v.trim() : v) !== null).length > most;
    const isTemporal = known.length > 0 && known.filter(isDate).length > most;
    return { name, index, isNumeric, isTemporal, isText: !isNumeric && !isTemporal, uniqueValues: new Set(known).size };
  });
}

/** The chart that suits the columns, and which of them go where. */
export function detectBestChart(columns: Column[], rows: number): { type: ChartType | "kpi"; x: number; y: number[] } {
  const numeric = columns.filter((c) => c.isNumeric).map((c) => c.index);
  const temporal = columns.find((c) => c.isTemporal);
  const text = columns.find((c) => c.isText);
  if (rows === 1 && numeric.length) return { type: "kpi", x: 0, y: [numeric[0]] };
  if (numeric.length === 1 && !text && !temporal && rows > 5) return { type: "histogram", x: numeric[0], y: numeric };
  return { ...plotted(columns), type: kindOf(columns, rows) };
}

function kindOf(columns: Column[], rows: number): ChartType {
  const numeric = columns.filter((c) => c.isNumeric).length;
  if (numeric && columns.some((c) => c.isTemporal)) return "line";
  const text = columns.some((c) => c.isText);
  if (numeric >= 2 && !text) return "scatter";
  // More names than fit under columns read better beside bars.
  return text && numeric && rows > 12 ? "hbar" : "bar";
}

/** The column along the axis and the columns drawn over it, whatever the chart. */
export function plotted(columns: Column[]): { x: number; y: number[] } {
  const numeric = columns.filter((c) => c.isNumeric).map((c) => c.index);
  const along = columns.find((c) => c.isTemporal) ?? columns.find((c) => c.isText);
  if (along && numeric.length) return { x: along.index, y: numeric.slice(0, 4) };
  if (numeric.length >= 2) return { x: numeric[0], y: numeric.slice(1, 5) };
  return { x: 0, y: [numeric[0] ?? Math.min(1, columns.length - 1)] };
}

/** The charts that can draw a series per name. */
const BY_NAME = new Set(["bar", "grouped", "hbar", "line", "area", "stacked", "stacked100", "stacked_area"]);

/** Drawn from the rows as the query gives them: a column that gave another type its series is one of theirs here. */
const AS_THEY_ARE = new Set(["pie", "donut", "treemap", "funnel", "waterfall", "sparkline", "heatmap", "sankey", "bubble", "histogram", "gauge", "progress", "bullet"]);

/**
 * The encoding with the column that names a series filled in, where the widget says nothing of it and the rows can
 * only be read that way: a row per month and category would otherwise be drawn as one line that jumps between them.
 */
export function splitBy<E extends { x?: string; y?: string; color?: string }>(type: string, columns: string[], rows: Row[], encoding?: E | null): E | null {
  const given = AS_THEY_ARE.has(type) ? null : (encoding ?? null);
  if (given?.color || !BY_NAME.has(type) || columns.length < 3) return given;
  const cols = analyzeColumns(columns, rows);
  const x = given?.x ? columns.indexOf(given.x) : plotted(cols).x;
  const numbers = cols.filter((c) => c.isNumeric && c.index !== x);
  const y = given?.y ? columns.indexOf(given.y) : numbers.length === 1 ? numbers[0].index : -1;
  const names = cols.filter((c) => !c.isNumeric && c.index !== x && c.index !== y);
  if (x < 0 || y < 0 || names.length !== 1 || cols[x].isNumeric) return given;
  const color = names[0].index;
  const places = new Set(rows.map((r) => String(r[x])));
  const pairs = new Set(rows.map((r) => JSON.stringify([String(r[x]), String(r[color] ?? "")])));
  if (places.size === rows.length || pairs.size < rows.length) return given;
  return { ...given, x: columns[x], y: columns[y], color: columns[color] } as E;
}

const inOrder = (values: Cell[]) => values.every((v, i) => !i || String(values[i - 1]) <= String(v)) || values.every((v, i) => !i || String(values[i - 1]) >= String(v));

/** More series than there are colours: the largest are the ones to tell apart. */
const MANY = 8;

/** One column per value of the `color` column. Null when the encoding does not fit the result. */
export function pivotByColor(columns: string[], rows: Row[], encoding?: { x?: string; y?: string; color?: string } | null) {
  if (!encoding?.color) return null;
  // The query builder names a date column after how it is grouped: event_date_month.
  const find = (name?: string) => {
    if (!name) return -1;
    const exact = columns.indexOf(name);
    return exact >= 0 ? exact : columns.findIndex((c) => c.startsWith(`${name}_`));
  };
  const color = find(encoding.color);
  if (color < 0) return null;
  const x = encoding.x ? find(encoding.x) : columns.findIndex((_, i) => i !== color);
  const y = encoding.y ? find(encoding.y) : columns.findIndex((_, i) => i !== color && i !== x);
  if (x < 0 || y < 0) return null;
  const sizes = new Map<string, number>();
  for (const r of rows) sizes.set(String(r[color] ?? ""), (sizes.get(String(r[color] ?? "")) ?? 0) + Math.abs(numberIn(r[y]) ?? 0));
  const names = [...sizes.keys()].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  if (names.length > MANY) names.sort((a, b) => sizes.get(b)! - sizes.get(a)!);
  const found = new Map<string, { at: Cell; values: Map<string, Cell> }>();
  for (const row of rows) {
    const key = String(row[x]);
    if (!found.has(key)) found.set(key, { at: row[x], values: new Map() });
    found.get(key)!.values.set(String(row[color] ?? ""), row[y]);
  }
  const places = [...found.values()];
  // A date the first name has no row for would otherwise come after the last one it has.
  const dates = places.map((p) => p.at);
  if (dates.every(isDate) && !inOrder(dates)) places.sort((a, b) => (String(a.at) < String(b.at) ? -1 : 1));
  return {
    columns: [columns[x], ...names],
    rows: places.map(({ at, values }) => [at, ...names.map((n) => values.get(n) ?? null)] as Row),
  };
}

/** What one step of a column of dates covers. */
export function grainOf(values: Cell[]): string {
  const days = values.filter(isDate) as string[];
  if (days.some((d) => d.length > 10 && !/^00:00(:00)?/.test(d.slice(11)))) return "hour";
  if (!days.every((d) => d.slice(8, 10) === "01")) return "day";
  const months = [...new Set(days.map((d) => +d.slice(0, 4) * 12 + +d.slice(5, 7) - 1))].sort((a, b) => a - b);
  const steps = months.slice(1).map((m, i) => m - months[i]);
  if (steps.length && months.every((m) => m % 12 === 0)) return "year";
  if (steps.length > 1 && months.every((m) => m % 3 === 0)) return "quarter";
  return "month";
}

const SAVED_FORMATS: Record<string, (l: Locale, d: Date) => string> = {
  "YYYY-MM-DD": (_, d) => d.toISOString().slice(0, 10),
  "MMM DD": (l, d) => date(l, d, { day: "numeric", month: "short" }),
  "MMM YYYY": (l, d) => date(l, d, { month: "short", year: "numeric" }),
  "DD/MM/YYYY": (_, d) => d.toISOString().slice(0, 10).split("-").reverse().join("/"),
  "MM/DD/YYYY": (_, d) => d.toISOString().slice(0, 10).replace(/(\d+)-(\d+)-(\d+)/, "$2/$3/$1"),
  YYYY: (_, d) => String(d.getUTCFullYear()),
  "Q YYYY": (_, d) => `Q${Math.floor(d.getUTCMonth() / 3) + 1} ${d.getUTCFullYear()}`,
};

export interface Along {
  /** The cells as they came, for whoever asks what was clicked. */
  raw: Cell[];
  /** In full, for the tooltip and the table. */
  full: string[];
  /** On the axis; `before` is the label drawn to the left of it. */
  tick: (i: number, before?: number) => string;
  /** Dates and numbers have an order, so some of their labels can be left out. */
  ordered: boolean;
}

/** The column along the axis as text. */
export function along(locale: Locale, column: Column | undefined, rows: Row[], config: ChartConfig, empty: string): Along {
  const raw = rows.map((r) => r[column?.index ?? 0]);
  if (column?.isTemporal) {
    const saved = SAVED_FORMATS[config.dateFormat ?? ""];
    if (saved) {
      const text = raw.map((v) => {
        const d = calendarDate(String(v ?? ""));
        return d ? saved(locale, d) : String(v ?? empty);
      });
      return { raw, full: text, tick: (i) => text[i], ordered: true };
    }
    const grain = grainOf(raw);
    const days = raw.map((v) => String(v ?? empty));
    return {
      raw,
      full: days.map((v) => periodText(locale, v, grain)),
      tick: (i, before) => tickText(locale, days[i], grain, before === undefined ? undefined : days[before]),
      ordered: true,
    };
  }
  const text = raw.map((v) => (v === null || v === undefined || v === "" ? empty : String(v)));
  return { raw, full: text, tick: (i) => text[i], ordered: !!column?.isNumeric };
}

/** Readable words for a column name: `amount_ex_vat` is "Amount ex vat". */
export function readable(name: string): string {
  const words = String(name ?? "").replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/[_\s]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "";
}

/** What a column is called where nobody has named it. */
export const nameOf = (name: string, locale: Locale): string => (name === "previous_period" ? word(locale, "before") : readable(name));

const HOW: Record<string, Record<string, (of: string) => string>> = {
  en: {
    avg: (of) => `Average ${of}`,
    count: (of) => `Number of ${of}`,
    count_distinct: (of) => `Number of different ${of}`,
    min: (of) => `Lowest ${of}`,
    max: (of) => `Highest ${of}`,
  },
  nb: {
    avg: (of) => `Snitt av ${of}`,
    count: (of) => `Antall ${of}`,
    count_distinct: (of) => `Antall ulike ${of}`,
    min: (of) => `Laveste ${of}`,
    max: (of) => `Høyeste ${of}`,
  },
};
const BUILT = /^(.+?)_(count_distinct|sum|avg|count|min|max|day|week|month|quarter|year)$/;

/**
 * What a column of the widget builder is called where nobody has named it.
 * The builder names a sum of `amount` `amount_sum`: that reads "Amount", and
 * an average "Average amount".
 */
export function builtLabel(name: string, locale: Locale = "en"): string {
  const [, of, how] = BUILT.exec(name) ?? [];
  if (!of) return readable(name);
  const said = HOW[locale === "nb" ? "nb" : "en"][how];
  return said ? said(readable(of).toLowerCase()) : readable(of);
}
