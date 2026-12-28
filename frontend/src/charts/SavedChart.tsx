import { useMemo } from "react";
import Chart, { type ChartProps } from "./Chart";
import { analyzeColumns, builtLabel, numberIn, pivotByColor, plotted, splitBy } from "./columns";
import { fold } from "./fold";
import type { Locale } from "./format";
import { restColor } from "./style";
import type { ChartConfig, Row } from "./types";

/** What a saved widget says about its columns, on top of how its chart looks. */
export interface SavedConfig extends ChartConfig {
  columnEncoding?: { x?: string; y?: string; color?: string } | null;
  nullHandling?: string | null;
  /** `table` is there for a widget made in the builder: its columns have the builder's names. */
  _visual?: { columnDisplayNames?: Record<string, string> | null; table?: unknown } | null;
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
  columns.map((c) => config?._visual?.columnDisplayNames?.[c] || (config?._visual?.table ? builtLabel(c, locale) : c));

type Props = Omit<ChartProps, "x" | "y" | "config"> & {
  config?: SavedConfig | null;
  /** Every column after the first is drawn, as in the rows of a saved answer. */
  every?: boolean;
  /** The columns whose rows are parts of one sum: each can be said as a share of it. */
  adds?: string[];
};

/** The chart of a saved widget, from the rows its query gives. `onPick` gets the column as the query names it. */
export default function SavedChart({ type, columns, rows, config, every, adds, rest, left, onPick, ...props }: Props) {
  const shown = useMemo(() => {
    const pivoted = every ? null : pivotByColor(columns, rows, splitBy(type, columns, rows, config?.columnEncoding));
    // A saved answer comes with the names there are to show.
    const data = every ? { columns, rows, rest, left } : fold(type, (pivoted ?? { columns }).columns, (pivoted ?? { rows }).rows, !!pivoted, config, props.locale ?? "en");
    const names = displayNames(data.columns, config, props.locale);
    const named = new Map(data.columns.map((c, i) => [c, names[i]]));
    const own = config?.seriesColors;
    const whole = !every && !pivoted && adds?.length ? wholeOf(columns, rows, adds) : null;
    return {
      source: data.columns,
      columns: names,
      rest: data.rest,
      left: data.left,
      rows: withoutNulls(data.rows, config?.nullHandling),
      // Each value of the colour column is a series, however many there are.
      y: pivoted || every ? names.slice(1).map((_, i) => i + 1) : undefined,
      // Colours and columns are saved under the names the query gives.
      config: {
        ...config,
        ...(whole ? { adds: true, whole } : {}),
        seriesColors: { ...(data.rest ? { [data.rest]: restColor(config ?? {}, data.rest) } : {}), ...Object.fromEntries(Object.entries(own ?? {}).map(([k, v]) => [named.get(k) ?? k, v])) },
        settled: every || !!config?.rows,
        comboBarColumns: config?.comboBarColumns?.map((c) => named.get(c) ?? c),
      },
    };
  }, [type, columns, rows, config, every, adds, rest, left, props.locale]);
  return (
    <Chart
      {...props}
      rest={shown.rest}
      left={shown.left}
      type={type}
      columns={shown.columns}
      rows={shown.rows}
      x={shown.y && 0}
      y={shown.y}
      config={shown.config}
      onPick={onPick && ((name, value) => onPick(shown.source[shown.columns.indexOf(name)], value))}
    />
  );
}
