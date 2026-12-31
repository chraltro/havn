import { useMemo } from "react";
import Chart, { type ChartProps } from "./Chart";
import { analyzeColumns, builtLabel, numberIn, pivotByColor, placeOf, plotted, splitBy, textOf } from "./columns";
import { fold } from "./fold";
import { calendarDate, date, valueText, type Locale } from "./format";
import { measureOf } from "./measure";
import { coin, restColor } from "./style";
import type { Cell, ChartConfig, Row } from "./types";
import { word } from "./words";

/** What a saved widget says about its columns, on top of how its chart looks. */
export interface SavedConfig extends ChartConfig {
  columnEncoding?: { x?: string; y?: string; color?: string; size?: string } | null;
  nullHandling?: string | null;
  /** `table` is there for a widget made in the builder: its columns have the builder's names. */
  columnFormats?: Record<string, { name?: string | null }> | null;
  _visual?: { columnDisplayNames?: Record<string, string> | null; table?: unknown; readAs?: Record<string, string> | null } | null;
}

/** Nulls as the widget asks for them. Left alone, a chart has a gap there. */
export function withoutNulls(rows: Row[], handling?: string | null): Row[] {
  const instead = handling === "zero" ? 0 : handling === "na" ? "N/A" : undefined;
  return instead === undefined ? rows : rows.map((row) => row.map((v) => v ?? instead));
}

/** What the numbers of a chart with one per name come to, when they are parts of one sum. */
function wholeOf(columns: string[], rows: Row[], adds: string[]): number | null {
  const cols = analyzeColumns(columns, rows);
  const { x, y } = plotted(cols);
  if (y.length !== 1 || !cols[x]?.isText || !adds.includes(columns[y[0]])) return null;
  const values = rows.map((r) => numberIn(r[y[0]]) ?? 0);
  return values.some((v) => v < 0) ? null : values.reduce((t, v) => t + v, 0) || null;
}

/** What each column is called on the page: the name someone gave it, else readable words for a builder's column. */
export const displayNames = (columns: string[], config?: SavedConfig | null, locale: Locale = "en"): string[] =>
  columns.map((c) => config?.columnFormats?.[c]?.name || config?._visual?.columnDisplayNames?.[c] || (config?._visual?.table ? builtLabel(c, locale) : c));

/** The columns somebody has put on the axes of a chart without a series per name, or nothing where nobody has. */
function chosenPlaces(type: string, columns: string[], rows: Row[], config?: SavedConfig | null): { x?: number; y?: number[] } {
  const said = config?.columnEncoding;
  const [x, y, size] = [said?.x, said?.y, said?.size].map((name) => placeOf(columns, name));
  if (type === "bubble" && Math.max(x, y, size) >= 0) {
    const left = analyzeColumns(columns, rows, config?.readAs).filter((c) => c.isNumeric && ![x, y, size].includes(c.index)).map((c) => c.index);
    const [along, up, area] = [x, y, size].map((i) => (i >= 0 ? i : (left.shift() ?? -1)));
    return along >= 0 && up >= 0 && area >= 0 ? { x: along, y: [up, area] } : {};
  }
  if (x < 0 && y < 0) return {};
  const usual = plotted(analyzeColumns(columns, rows, config?.readAs));
  const along = x >= 0 ? x : usual.x;
  const up = y >= 0 ? [y] : usual.y.filter((i) => i !== along);
  return up.length && !up.includes(along) ? { x: along, y: up } : {};
}

/** The columns a chart is drawn from, and those that are only said in the box at a mark. */
function withoutTips(columns: string[], rows: Row[], tips?: string[] | null): { columns: string[]; rows: Row[]; only: string[] } {
  const only = columns.filter((c) => tips?.includes(c));
  if (!only.length || only.length >= columns.length - 1) return { columns, rows, only: [] };
  const kept = columns.map((_, i) => i).filter((i) => !only.includes(columns[i]));
  return { columns: kept.map((i) => columns[i]), rows: rows.map((r) => kept.map((i) => r[i])), only };
}

/** A cell in the box at a mark: a number and a day as they are written elsewhere, and text as it is. */
function tipText(v: Cell, locale: Locale): string {
  if (v === null || v === undefined || v === "") return word(locale, "no_number");
  const day = typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v) ? calendarDate(v) : null;
  if (day) return date(locale, day, { day: "numeric", month: "short", year: "numeric" });
  return typeof v === "number" ? valueText(locale, v) : textOf(v, locale);
}

/** Charts with a colour for each row and not one for all of them. */
const EACH_NAME = ["pie", "donut", "treemap"];

/** The value a series was named after, as the query gives it. */
const cellOf = (columns: string[], rows: Row[], split: string | null, name: string): Cell =>
  split ? (rows.find((r) => String(r[columns.indexOf(split)] ?? "") === name)?.[columns.indexOf(split)] ?? name) : name;

type Props = Omit<ChartProps, "x" | "y" | "config" | "onPick" | "measure"> & {
  /** What the numbers are, where the columns are names from the data. */
  label?: string | null;
  onPick?: (column: string, value: Cell, also?: { column: string; value: Cell }) => void;
  /** The column the series of a saved answer are names from. */
  split?: string | null;
  config?: SavedConfig | null;
  /** Every column after the first is drawn, as in the rows of a saved answer. */
  every?: boolean;
  /** The columns whose rows are parts of one sum: each can be said as a share of it. */
  adds?: string[];
};

/** The chart of a saved widget, from the rows its query gives. `onPick` gets the column as the query names it. */
export default function SavedChart({ type, columns: all, rows: allRows, config: saved, every, split, adds, rest, left, label, unit, unitSaid, onPick, ...props }: Props) {
  const { columns, rows, only } = useMemo(() => withoutTips(all, allRows, saved?.tipColumns), [all, allRows, saved?.tipColumns]);
  const shown = useMemo(() => {
    const config = saved?._visual?.readAs ? { ...saved, readAs: saved._visual.readAs } : saved;
    const by = every ? null : splitBy(type, columns, rows, config?.columnEncoding, config?.readAs, config?.colorNames);
    const pivoted = pivotByColor(columns, rows, by);
    const counted = pivoted && (by?.y ?? columns.find((c) => c !== by?.x && c !== by?.color));
    // A saved answer comes with the names there are to show.
    const data = every ? { columns, rows, rest, left } : fold(type, (pivoted ?? { columns }).columns, (pivoted ?? { rows }).rows, !!pivoted, config, props.locale ?? "en");
    // A series named after a yes or a no is called that, and is still known by its value.
    const at = pivoted && by?.color ? columns.indexOf(by.color) : -1;
    const words = new Map(at < 0 ? [] : rows.flatMap((r) => (typeof r[at] === "boolean" ? [[String(r[at]), textOf(r[at], props.locale ?? "en")] as const] : [])));
    const names = displayNames(data.columns, config, props.locale).map((n, i) => (n === data.columns[i] ? (words.get(n) ?? n) : n));
    const named = new Map(data.columns.map((c, i) => [c, names[i]]));
    const own = config?.seriesColors;
    const whole = !every && !pivoted && adds?.length ? wholeOf(columns, rows, adds) : null;
    const placed = every || pivoted ? null : chosenPlaces(type, columns, rows, config);
    return {
      source: data.columns,
      split: by?.color && pivoted ? by.color : null,
      counted: counted ? displayNames([counted], config, props.locale)[0] : null,
      columns: names,
      rest: data.rest,
      left: data.left,
      rows: withoutNulls(data.rows, config?.nullHandling),
      // Each value of the colour column is a series, however many there are.
      x: pivoted || every ? 0 : placed?.x,
      y: pivoted || every ? names.slice(1).map((_, i) => i + 1) : placed?.y,
      // Colours and columns are saved under the names the query gives.
      config: {
        ...config,
        ...(whole ? { adds: true, whole } : {}),
        ...(pivoted ? { byName: true } : {}),
        seriesColors: { ...(data.rest ? { [data.rest]: restColor(config ?? {}, data.rest) } : {}), ...Object.fromEntries(Object.entries(own ?? {}).map(([k, v]) => [named.get(k) ?? k, v])) },
        settled: every || !!config?.rows,
        comboBarColumns: config?.comboBarColumns?.map((c) => named.get(c) ?? c),
        ...(config?.readAs ? { readAs: Object.fromEntries(Object.entries(config.readAs).map(([k, v]) => [named.get(k) ?? k, v])) } : {}),
        colorNames: config?.colorNames && displayNames(config.colorNames, config, props.locale),
        labelSeries: config?.labelSeries && displayNames(config.labelSeries, config, props.locale),
        rightColumns: config?.rightColumns?.map((c) => named.get(c) ?? c),
      },
    };
  }, [type, columns, rows, saved, every, adds, rest, left, props.locale]);
  const also = useMemo(() => {
    const names = displayNames(only, saved, props.locale);
    // A chart with a series per name has many rows at each place, and none of them speaks for it.
    if (!only.length || shown.config.byName) return undefined;
    const at = shown.x ?? plotted(analyzeColumns(columns, rows, saved?._visual?.readAs)).x;
    const places = only.map((c) => all.indexOf(c));
    const said = new Map(allRows.map((r) => [String(r[all.indexOf(columns[at])]), r] as const).reverse());
    return (raw: Cell) => {
      const row = said.get(String(raw));
      return row ? places.map((p, i) => ({ name: names[i], value: tipText(row[p], props.locale ?? "en") })) : [];
    };
  }, [all, allRows, columns, rows, only, saved, shown, props.locale]);
  // The series are names here, so none of them says what the numbers are.
  const of = shown.counted ?? (split ? label : null);
  const measured = of && (type === "stacked100" ? word(props.locale ?? "en", "in_shares", { name: of }) : measureOf({ label: of, unit: coin(shown.config) ?? unit, unitSaid: !!coin(shown.config) || unitSaid, title: props.name }));
  // A name has one colour in every chart of a saved answer, whichever chart it is.
  const named = every && !shown.config.colorNames ? (split ?? (EACH_NAME.includes(type) ? columns[0] : null)) : null;
  return (
    <Chart
      {...props}
      named={named}
      measure={of ? (shown.config.yAxisLabel ? null : measured) : undefined}
      also={also}
      unit={unit}
      unitSaid={unitSaid}
      rest={shown.rest}
      left={shown.left}
      type={type}
      columns={shown.columns}
      rows={shown.rows}
      x={shown.x}
      y={shown.y}
      config={shown.config}
      source={shown.source}
      onPick={
        onPick &&
        ((name, value, part) => {
          const by = shown.split ?? split;
          const of = part && part !== shown.rest && by ? shown.source[shown.columns.indexOf(part)] : undefined;
          onPick(shown.source[shown.columns.indexOf(name)], value, ...(of === undefined ? [] : [{ column: by!, value: cellOf(all, allRows, shown.split, of) }]));
        })
      }
    />
  );
}
