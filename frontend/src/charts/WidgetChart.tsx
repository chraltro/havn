import { useMemo } from "react";
import Bars from "./Bars";
import Chart from "./Chart";
import { more } from "./more";
import { builtLabel, inPairs, isDate, nameOf, numberIn, textOf } from "./columns";
import { decimals, type Locale } from "./format";
import SavedChart, { withoutNulls, type SavedConfig } from "./SavedChart";
import { OF_ONE } from "./shared";
import { word as say } from "./words";
import { Marked } from "./marks";
import SeriesChart, { type SeriesOf } from "./SeriesChart";
import type { Left } from "./fold";
import { measureOf } from "./measure";
import { unsaid } from "./rounding";
import { numbersOf, restColor } from "./style";
import { everyPeriod, type Point } from "./TimeChart";
import type { Cell, Row } from "./types";

/** The first column of a heat map is names, also where they look like numbers. */
const NAMES = { "": "category" };

/** The result of a widget: its columns and rows, and for a saved answer what the server says of them. */
export interface WidgetData {
  columns: string[];
  rows: Row[];
  /** A readable word for each column. */
  labels?: Record<string, string> | null;
  /** Which columns can be read against one axis. */
  series?: (Omit<SeriesOf, "mark"> & { mark: SeriesOf["mark"] | "slice" })[] | null;
  grain?: string | null;
  /** What the names past the last one shown are called together. */
  rest?: string | null;
  /** What they are, for a reader who may open it. */
  left?: Left | null;
  /** The numbers are parts of a whole, and what that is. */
  adds?: boolean;
  whole?: number | null;
  /** Of a query of its own: the columns whose rows are parts of one sum. */
  sums?: string[];
  unit?: string | null;
  /** What the number of the chart is called. */
  label?: string | null;
  /** The number stands over the chart with its unit. */
  above?: boolean;
  /** True for a chart that nobody has set anything on that a plain list of bars could not follow. */
  usual?: boolean;
  /** The column whose names are the series. */
  split?: string | null;
}

interface Props {
  type: string;
  data: WidgetData;
  config?: SavedConfig | null;
  name?: string;
  locale?: Locale;
  height?: number;
  fill?: boolean;
  text?: number;
  print?: number;
  onPick?: (column: string, value: Cell, also?: { column: string; value: Cell }) => void;
}

/** The chart of a widget, the same in the engineer view, on a published page and in the simple view. */
export default function WidgetChart({ type, data, config, name = "", locale = "en", height = 40, fill, text, print, onPick }: Props) {
  const { columns, rows, labels, series, rest, left, adds, whole, sums, unit, label, above, usual } = data;
  // The numbers can be per month while the chart has one bar for each name.
  const grain = rows.every((r) => r[0] === null || isDate(r[0])) ? data.grain : null;
  const own = useMemo<SavedConfig>(
    () => ({
      ...config,
      adds,
      whole,
      ...(grain && ["bar", "line", "area"].includes(type) ? { overTime: true } : {}),
      seriesColors: { ...(rest ? { [rest]: restColor(config ?? {}, rest) } : {}), ...config?.seriesColors },
      _visual: {
        ...config?._visual,
        // How the numbers of an answer are spread, also where the names they stand by are numbers, such as a grade.
        ...(label && columns.length > 1 && ["histogram", "boxplot"].includes(type) ? { readAs: { [columns[0]]: "category", ...config?._visual?.readAs } } : {}),
        columnDisplayNames: {
          // With series the columns are names from the data, and stay as they are written there.
          ...Object.fromEntries((series ? [] : columns).map((c) => [c, config?._visual?.table ? builtLabel(c, locale) : nameOf(c, locale)])),
          ...labels,
          ...config?._visual?.columnDisplayNames,
        },
      },
    }),
    [config, label, labels, rest, adds, whole, columns, series, locale, grain, type],
  );
  // A month nothing was booked in is a gap, and not a month that was never there.
  const steps = useMemo(
    () => (own.overTime && columns.length === 2 && rows.every((r) => typeof r[0] === "string") ? (everyPeriod(rows as Point[], grain) as Row[]) : rows),
    [own.overTime, columns, rows, grain],
  );
  /** The cell a bar's name was written from; a name out of the rest is as it stands. */
  const cellOf = (raw: string | null): Cell => (raw === null ? null : (rows.find((r) => textOf(r[0], locale) === raw)?.[0] ?? raw));
  // A percentage and an amount have an axis each, which rows alone do not say.
  const apart = !!series && (new Set(series.map((s) => s.panel)).size > 1 || series.some((s) => s.axis));
  if (apart && OF_ONE.includes(type))
    return <SavedChart type={type} columns={columns.slice(0, 2)} rows={rows.map((r) => r.slice(0, 2))} config={own} label={label} unit={unit} unitSaid={above} every rest={rest} left={left} name={name} locale={locale} height={height} fill={fill} text={text} print={print} onPick={onPick} />;
  if (type === "heatmap" && series) {
    const names = series.map((s) => own._visual?.columnDisplayNames?.[s.name] || s.name);
    const counted = measureOf({ label, unit, unitSaid: above, title: "" }) ?? label ?? "";
    return <Chart type={type} columns={["", columns[0], counted]} rows={inPairs(names, rows)} config={{ ...own, readAs: NAMES }} measure={own.xAxisLabel || measureOf({ label, unit, unitSaid: above, title: name })} name={name} locale={locale} height={height} fill={fill} text={text} print={print} />;
  }
  if (type === "hbar" && !grain && usual && !apart && columns.length === 2)
    return (
      <div ref={fill ? more : undefined} className={fill ? "hv-list" : undefined}>
        <Marked column={columns[0]}>
          <Bars
            rows={rows.map((r) => [r[0] === null ? null : textOf(r[0], locale), numberIn(r[1])])}
            measure={own.xAxisLabel || measureOf({ label: own._visual?.columnDisplayNames?.[columns[1]] ?? label, unit, unitSaid: above, title: name })}
            // The figure and the line above say what it is; eight times "dager" says no more than once.
            unit={unsaid(unit)}
            amounts={unit === "%" ? null : own.amounts}
            color={config?.seriesColors?.[columns[1]] ?? (Array.isArray(config?.palette) ? config.palette[0] : undefined)}
            colors={config?.seriesColors}
            scaled={config?.valueColors}
            lines={config?.referenceLines}
            textSize={config?.textSize}
            adds={adds}
            whole={whole}
            rest={rest}
            left={left}
            name={name}
            locale={locale}
            onPick={onPick && ((raw) => onPick(columns[0], cellOf(raw)))}
          />
        </Marked>
      </div>
    );
  if (apart) {
    const word = (n: string) => own._visual?.columnDisplayNames?.[n] || n;
    if (type === "hbar") {
      const others = series.slice(1);
      const chosen = own.decimalPrecision != null || (!!own.numberFormat && own.numberFormat !== "auto");
      const beside = others.map((_, i) => decimals(rows.map((r) => Number(r[i + 2]) || 0), others[i].unit));
      return (
        <div ref={fill ? more : undefined} className={fill ? "hv-list" : undefined}>
          <Marked column={columns[0]}>
            <Bars
              rows={rows.map((r) => [r[0] === null ? null : textOf(r[0], locale), r[1] === null ? null : Number(r[1])])}
              aside={rows.map((r) => others.map((s, i) => (r[i + 2] === null ? "" : numbersOf(locale, own, s.unit, beside[i]).value(Number(r[i + 2])))).join(", "))}
              heads={others.length === 1 ? [word(series[0].name), word(others[0].name)] : undefined}
              caption={say(locale, "beside", { first: word(series[0].name), others: others.map((s) => word(s.name)).join(", ") })}
              unit={unsaid(series[0].unit)}
              amounts={series[0].unit === "%" ? null : own.amounts}
              write={chosen ? numbersOf(locale, own, unsaid(series[0].unit)).value : undefined}
              color={config?.seriesColors?.[series[0].name] ?? (Array.isArray(config?.palette) ? config.palette[0] : undefined)}
              colors={config?.seriesColors}
              scaled={config?.valueColors}
              lines={config?.referenceLines}
              textSize={config?.textSize}
              adds={adds}
              whole={whole}
              rest={rest}
              left={left}
              name={name}
              locale={locale}
              onPick={onPick && ((raw) => onPick(columns[0], cellOf(raw)))}
            />
          </Marked>
        </div>
      );
    }
    const line = !grain && (type === "line" || type === "area") ? type : type === "area" ? "area" : null;
    return (
      <Marked column={columns[0]}>
        <SeriesChart
          rows={withoutNulls(rows, config?.nullHandling).map(([at, ...values]) => [String(at ?? ""), ...(values as (number | null)[])])}
          series={series.map((s) => ({ ...s, name: word(s.name), mark: line ?? (s.mark === "slice" ? "column" : s.mark) }))}
          grain={grain}
          config={{ ...own, seriesColors: Object.fromEntries(Object.entries(own.seriesColors ?? {}).map(([k, v]) => [word(k), v])) }}
          left={left}
          name={name}
          locale={locale}
          height={height}
          fill={fill}
          text={text}
          onPick={onPick && ((place, part) => onPick(columns[0], rows.find((r) => String(r[0] ?? "") === place)?.[0], ...(part && data.split && part !== rest ? [{ column: data.split, value: part }] : [])))}
        />
      </Marked>
    );
  }
  return (
    <SavedChart type={type} columns={columns} rows={steps} config={own} label={label} unit={unit} unitSaid={above} every={!!series} split={data.split} adds={sums} rest={rest} left={left} name={name} locale={locale} height={height} fill={fill} text={text} print={print} onPick={onPick} />
  );
}
