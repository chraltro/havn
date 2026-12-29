import type { CSSProperties } from "react";
import type { ColumnFormat } from "./cellFormat";
import { numberIn } from "./columns";
import { asText } from "./contrast";
import { readableOn } from "./rules";
import { textScale } from "./style";
import type { Cell } from "./types";

/** How somebody has asked for a table to look: the settings of the widget. */
export interface TableConfig {
  columnFormats?: Record<string, ColumnFormat> | null;
  tableHead?: string | null;
  tableStripes?: boolean | null;
  textSize?: unknown;
}

export interface TableLook {
  /** What the whole table has. */
  table?: CSSProperties;
  head: (column: number) => CSSProperties | undefined;
  cell: (value: unknown, column: number, row: number) => CSSProperties | undefined;
}

/** The styles of a table of `columns`, or null where nobody has chosen anything. `rows` are those a bar in a cell is measured against. */
export function tableLook(config: TableConfig | null | undefined, columns: string[], rows: unknown[][]): TableLook | null {
  const asked = columns.map((c) => config?.columnFormats?.[c]);
  const { tableHead, tableStripes, textSize } = config ?? {};
  const scale = textScale(textSize);
  if (!tableHead && !tableStripes && scale === 1 && !asked.some((a) => a?.align || a?.width || a?.bar)) return null;
  const reach = asked.map((a, j) => (a?.bar ? rows.reduce<[number, number]>(([low, high], r) => [Math.min(low, numberIn(r[j] as Cell) ?? 0), Math.max(high, numberIn(r[j] as Cell) ?? 0)], [0, 0]) : null));
  const place = (j: number): CSSProperties => ({
    ...(asked[j]?.align && { textAlign: asked[j]!.align as "left" }),
    ...(asked[j]?.width && { width: asked[j]!.width!, minWidth: asked[j]!.width!, maxWidth: asked[j]!.width!, overflow: "hidden", textOverflow: "ellipsis" }),
  });
  const bar = (value: unknown, j: number): CSSProperties | undefined => {
    const v = numberIn(value as Cell);
    const [low, high] = reach[j] ?? [0, 0];
    if (!v || high === low) return undefined;
    const at = (n: number) => `${((100 * (n - low)) / (high - low)).toFixed(1)}%`;
    const [from, to] = [at(Math.min(0, v)), at(Math.max(0, v))];
    // Light enough on the page it is on for the number over it, and strong enough to be seen there.
    const color = `color-mix(in srgb, ${asText(asked[j]!.bar!)} 45%, transparent)`;
    return { backgroundImage: `linear-gradient(to right, transparent ${from}, ${color} ${from}, ${color} ${to}, transparent ${to})`, printColorAdjust: "exact" };
  };
  return {
    ...(scale !== 1 && { table: { fontSize: `${(scale * 13).toFixed(1)}px` } }),
    head: (j) => ({ ...place(j), ...(tableHead && { background: tableHead, color: readableOn(tableHead), printColorAdjust: "exact" }) }),
    cell: (v, j, i) => ({ ...place(j), ...(tableStripes && i % 2 === 1 && { backgroundColor: "color-mix(in srgb, currentColor 7%, transparent)", printColorAdjust: "exact" }), ...bar(v, j) }),
  };
}

const PLACE = new Set(["name", "width", "align", "bar"]);

/** The formats of the columns: what somebody has asked for, and for the rest how the page writes such numbers. */
export function formatsOf(asked: TableConfig["columnFormats"], page: TableConfig["columnFormats"]): Record<string, ColumnFormat> | undefined {
  if (!page) return asked ?? undefined;
  const out: Record<string, ColumnFormat> = { ...page };
  for (const [column, own] of Object.entries(asked ?? {})) {
    out[column] = Object.keys(own ?? {}).some((k) => !PLACE.has(k)) ? own : { ...withoutPlace(page[column]), ...own };
  }
  return out;
}

const withoutPlace = (of?: ColumnFormat): ColumnFormat => Object.fromEntries(Object.entries(of ?? {}).filter(([k]) => !PLACE.has(k)));
