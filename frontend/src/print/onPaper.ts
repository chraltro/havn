import { createContext, type CSSProperties } from "react";
import { tr, type StringId } from "../simple/strings";
import { periodText, spanText, type Locale } from "../charts/format";
import { readable } from "../charts/columns";
import { pressedText } from "../filters/words";

/** A table as it is written: every cell in words, for a sheet that has no room to work anything out. */
export interface WrittenTable {
  head: string[];
  numeric: boolean[];
  rows: (string | null)[][];
  styles?: (CSSProperties | undefined)[][];
  headStyles?: (CSSProperties | undefined)[];
  /** The size of the letters, where somebody has chosen one. */
  size?: CSSProperties["fontSize"];
  total?: string[] | null;
  /** What there is to say about the sums, right under them. */
  note?: string;
  /** How many rows there are, where not all of them came. */
  count: number;
  /** Which of the lines are the sum of those above them. */
  sums?: number[];
}

/** How many of the first `to` lines are rows. */
export const rowsIn = (table: WrittenTable, to = table.rows.length): number => to - (table.sums?.filter((i) => i < to).length ?? 0);

export interface Paper {
  locale: Locale;
  /** Another one for every size the cells are drawn in. */
  size: string;
  /** A table that did not have room for all of its rows or columns; it gets sheets of its own. */
  cut: (cell: string, table: { title: string; table: WrittenTable }) => void;
  /** Whether the tables that were cut stand in full after the dashboard, and on which sheet. */
  full: boolean;
  sheetOf: Record<string, number>;
}

/** Set round what is drawn for paper. */
export const PaperContext = createContext<Paper | null>(null);
/** The cell something is drawn in. */
export const PaperCell = createContext("");

/** What the reader has done to a card on the screen, by its id: opened a mark, sorted a table. The same card on paper starts there. */
export const asLeft = new Map<string, Record<string, unknown>>();
export const leave = (card: string, what: Record<string, unknown>) => {
  asLeft.set(card, { ...asLeft.get(card), ...what });
};

interface Chosen {
  filters?: { column: string; label?: string }[];
  parameters?: { name: string; label?: string; default?: unknown }[];
  values: Record<string, unknown>;
  given?: Record<string, unknown>;
  clicks?: { column: string; value: unknown }[];
}

const DAY = /^\d{4}-\d\d-\d\d/;

function chosenText(locale: Locale, value: unknown): string {
  if (Array.isArray(value)) return value.map((v) => chosenText(locale, v)).join(", ");
  if (value === true) return tr(locale, "filter.yes" as StringId);
  if (value && typeof value === "object") {
    const { from, to, min, max } = value as Record<string, unknown>;
    if (from && to) {
      const after = new Date(Date.parse(String(to).slice(0, 10)) + 86_400_000).toISOString().slice(0, 10);
      return spanText(locale, String(from).slice(0, 10), after);
    }
    const [low, high] = [from ?? min, to ?? max];
    return [low ?? "", high ?? ""].join(" – ").trim();
  }
  return String(value);
}

/** What the reader has chosen on the page, in words: a number on paper has nobody to ask what it is of. */
export function choicesText(locale: Locale, { filters = [], parameters = [], values, given = {}, clicks = [] }: Chosen): string[] {
  const nameOf = (column: string) => filters.find((f) => f.column === column)?.label || readable(column);
  const has = (v: unknown) => v !== null && v !== undefined && v !== "" && v !== false && !(Array.isArray(v) && !v.length);
  return [
    ...Object.entries(values).filter(([, v]) => has(v)).map(([c, v]) => `${nameOf(c)}: ${chosenText(locale, v)}`),
    ...clicks.map((c) => `${nameOf(c.column)}: ${DAY.test(String(c.value)) ? periodText(locale, String(c.value).slice(0, 10), "month") : pressedText(locale, c.value)}`),
    ...parameters.filter((p) => has(given[p.name] ?? p.default)).map((p) => `${p.label || readable(p.name)}: ${String(given[p.name] ?? p.default)}`),
  ];
}
