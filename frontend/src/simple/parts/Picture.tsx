import { useMemo, useState, type ReactNode } from "react";
import Bars from "../../charts/Bars";
import Chart from "../../charts/Chart";
import SeriesChart from "../../charts/SeriesChart";
import { restColor } from "../../charts/style";
import { addsUp, places, sizeOf } from "../../charts/rounding";
import type { ChartConfig } from "../../charts/types";
import { periodText } from "../../charts/format";
import { useCopy } from "../context";
import { cellUnit, measured, sentence, whole, withUnit, wordOf } from "../format";
import { CountedIn } from "../../charts/Tooltip";
import { ofSeveral } from "../chartLook";
import { columnLabel } from "../strings";
import { whichOf } from "../summary";
import type { FigureOf, Picture as PictureData } from "../types";

interface Props {
  picture: PictureData;
  /** What the numbers are, for a reader who cannot see the chart. */
  name: string;
  look?: ChartConfig | null;
  /** The period the page is about, when time stands along the axis. */
  marked?: { start: string; end: string } | null;
  caption?: string;
  /** What the numbers are, where the title does not say it. For one number: several have their names in the legend. */
  measure?: string | null;
  height?: number;
  fill?: boolean;
  text?: number;
  /** What all of the names come to, where they can be added up. */
  total?: number | null;
}

/** `total` is what all the names come to, where they can be added up, and `drawn` the numbers of those that are shown. */
export interface Others {
  total?: number | null;
  drawn: (number | null)[];
  unit?: string | null;
  /** What is counted, where it has no unit. */
  word?: string | null;
  amounts?: ChartConfig["amounts"];
}

/** What the figure is, when it is all of the names added up. */
export const totalOfAll = (of: FigureOf | null | undefined, value: number | null | undefined): number | null => (of?.kind === "all" && of.adds ? (value ?? null) : null);

/** What is not shown, or shown as one: "De 6 største av 20. Resten er lagt sammen som Andre." */
export function useLeftOut(p: Pick<PictureData, "names" | "shown" | "order"> & Partial<PictureData>, others?: Others): string | undefined {
  const { locale, t } = useCopy();
  const top = (order: "asc" | "desc" | "own" | "last", shown: number, total: number, ends?: PictureData["ends"]) =>
    sentence(t("chart.top", { which: whichOf(locale, order, shown, ends), total: whole(locale, total) }));
  const by = p.sorted_label && t("chart.sorted", { by: p.sorted_label.toLowerCase() });
  const said: string[] = [];
  if (p.names && p.shown && p.names > p.shown) {
    const most = top(p.split_order ?? p.order, p.shown, p.names, p.split ? null : p.ends);
    const total = others?.total ?? null;
    const drawn = others?.drawn ?? [];
    const rest = total === null ? 0 : total - drawn.reduce<number>((n, v) => n + (v ?? 0), 0);
    const beside = [...drawn, rest].filter((v): v is number => v !== null);
    const apart = !p.rest && !p.split && total !== null && !addsUp(beside, total, places([...beside, total], others!.unit, others!.amounts), sizeOf(others!.amounts, others!.unit));
    said.push(
      p.rest || p.series?.some((s) => s.rest)
        ? t("chart.rest", { top: most })
        : total !== null && !p.split
          ? t("chart.others", { top: most, value: withUnit(locale, measured(locale, rest, others!.unit, beside, others!.amounts), null, others!.unit?.trim() ? null : others!.word) })
          : most,
    );
    if (apart) said.push(t("table.rounded"));
  }
  if (p.along && p.along_shown && p.along > p.along_shown) said.push(p.picked ? t("chart.picked", { shown: p.along_shown, total: whole(locale, p.along) }) : top(p.order, p.along_shown, p.along, p.ends));
  if (by) said.push(by);
  if (p.split && p.grain && !p.split_grain && (p.split_order ?? p.order) === "desc" && p.names && p.shown && p.names > p.shown) said.push(t("chart.whole_time"));
  return said.length ? said.map((s, i) => (i < said.length - 1 && !s.endsWith(".") ? `${s}.` : s)).join(" ") : undefined;
}

/** The chart, and where it has room for only some of the names, a way to all of them as a list of bars. */
export default function Picture(props: Props) {
  const { locale, t } = useCopy();
  const { picture: p } = props;
  const [open, setOpen] = useState(false);
  // Several numbers in one chart have a name and a unit each.
  const [one] = p.series;
  const counted = one && p.series.every((s) => s.metric === one.metric) ? wordOf(columnLabel(locale, one.metric, one.label), one.unit) : null;
  const inWord = (chart: ReactNode) => <CountedIn.Provider value={counted}>{chart}</CountedIn.Provider>;
  if (!p.all?.length) return inWord(<Drawn {...props} />);
  const bars = p.form === "bars";
  const every: PictureData = {
    ...p,
    form: "bars",
    grain: null,
    split: undefined,
    split_grain: null,
    rows: p.all,
    series: bars ? p.series : [{ ...p.series[0], name: null, mark: "column", panel: 0, rest: false }],
    names: Math.max(p.names ?? 0, p.all.length),
    shown: p.all.length,
    order: bars ? p.order : "desc",
    ends: null,
    along: null,
    along_shown: null,
    picked: false,
    rest: false,
    left: null,
  };
  return (
    <>
      {inWord(<Drawn {...props} picture={open ? every : p} marked={open ? null : props.marked} />)}
      <button type="button" className="sv-textlink sv-small sv-noprint" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? t(bars ? "home.open_fewer" : "chart.again") : t("chart.all", { count: whole(locale, p.all.length) })}
      </button>
    </>
  );
}

/** A chart of more than one number over time: several of them, a split, bars per name, or shares of a whole. */
function Drawn({ picture: p, name, look, marked, caption, measure, height = 240, fill, text, total }: Props) {
  const { locale, t } = useCopy();
  const others = { total: p.form === "bars" ? total : null, drawn: p.rows.map((r) => r[1]), unit: p.series[0]?.unit, word: p.series[0] && wordOf(columnLabel(locale, p.series[0].metric, p.series[0].label)), amounts: look?.amounts };
  const { note, alone } = { note: useLeftOut(p, others), alone: p.form === "pie" ? p.rows.filter((r) => r[1]) : [] };
  const series = useMemo(
    () =>
      p.series.map((s) => ({
        name: s.rest
          ? t("chart.other")
          : p.split
            ? s.name === null
              ? t("value.none")
              : p.split_grain
                ? periodText(locale, s.name, p.split_grain)
                : s.name
            : columnLabel(locale, s.metric, s.label),
        unit: s.unit,
        panel: s.panel,
        mark: s.mark === "slice" ? ("column" as const) : s.mark,
        rest: s.rest,
        axis: s.axis,
      })),
    [p, locale, t],
  );
  const rows = useMemo(
    () => p.rows.map(([at, ...values], i): [string, ...(number | null)[]] => [at === null ? t(p.rest && i === p.rows.length - 1 ? "chart.other" : "value.none") : String(at), ...values]),
    [p, t],
  );
  const config = useMemo(() => ofSeveral(look, p.split || p.form === "pie" ? [] : p.series.map((s, i) => [s.metric, series[i].name]), p.series[0]?.metric), [look, p, series]);
  // Beside a legend that names the numbers, their unit is said once.
  const allIn = ([first, ...more]: { unit: string | null }[]) => (first?.unit?.trim() && more.length && more.every((s) => s.unit === first.unit) ? t("chart.all_in", { unit: first.unit.trim() }) : null);
  const other = t("chart.other");
  const rest = p.rest || p.series.some((s) => s.rest) ? other : null;
  const pie = useMemo(() => ({ ...config, seriesColors: { [other]: restColor(config ?? {}, other), ...config?.seriesColors }, settled: true, adds: p.adds, whole: p.whole }), [config, other, p]);
  if (p.form === "pie")
    return (
      <>
        <Chart
          type="pie"
          named={p.x}
          columns={["", series[0].name]}
          rows={rows}
          x={0}
          y={[1]}
          config={pie}
          rest={rest}
          left={p.left}
          name={name}
          measure={measure ?? null}
          locale={locale}
          height={height}
          fill={fill}
          text={text}
          print={680}
        />
        {alone.length === 1 && <p className="sv-small sv-tile-note">{t("chart.one_slice", { name: alone[0][0] ?? t("value.none") })}</p>}
        {note && <p className="sv-small sv-tile-note">{note}</p>}
      </>
    );
  if (p.form === "bars") {
    const alike = series.filter((s) => s.panel === 0).length;
    if (series.length === 1 || alike < series.length) {
      // Five more numbers after every name are a table, which the answer has.
      const others = series.slice(1, series.length > 5 ? 2 : undefined);
      const all = others.map((_, i) => p.rows.flatMap((r) => (r[i + 2] === null ? [] : [r[i + 2] as number])));
      return (
        <Bars
          rows={rows.map((r) => [r[0], r[1]])}
          under={p.beside}
          aside={others.length ? p.rows.map(([, , ...values]) => others.map((s, i) => (values[i] === null ? "" : measured(locale, values[i], cellUnit(s.unit), all[i]))).join(" · ")) : undefined}
          heads={others.length === 1 && !caption ? [series[0].name, others[0].name] : undefined}
          caption={caption ?? (others.length ? t("chart.beside", { first: series[0].name, others: others.map((s) => s.name).join(", ") }) : undefined)}
          // Eight times "dager" says no more than once in the figure above.
          unit={series[0].unit === "%" ? "%" : null}
          color={config?.seriesColors?.[series[0].name] ?? (Array.isArray(config?.palette) ? config.palette[0] : undefined)}
          colors={config?.seriesColors}
          losses={config?.losses}
          lines={config?.referenceLines}
          textSize={config?.textSize}
          amounts={config?.amounts}
          adds={p.adds}
          whole={p.whole}
          rest={rest}
          left={p.left}
          name={name}
          measure={others.length ? null : config?.xAxisLabel || measure}
          locale={locale}
          note={note}
        />
      );
    }
    const drawn = p.rows.map((r) => r.slice(1, alike + 1) as (number | null)[]);
    // The same amounts are not drawn twice, as themselves and in their sum.
    const summed = alike > 2 && drawn.every(([sum, ...parts]) => sum !== null && parts.every((v) => v !== null && v >= 0) && Math.abs(sum - parts.reduce<number>((n, v) => n + v!, 0)) <= Math.max(0.05, sum * 1e-6));
    return (
      <>
        <Chart
          type="hbar"
          columns={["", ...series.slice(0, alike).map((s) => s.name)]}
          rows={rows.map((r) => r.slice(0, alike + 1))}
          x={0}
          y={series.slice(0, alike).map((_, i) => i + 1)}
          config={summed ? { ...pie, summed } : pie}
          rest={rest}
          left={p.left}
          name={name}
          measure={allIn(series.slice(0, alike))}
          locale={locale}
          height={120}
          text={text}
          print={680}
        />
        {note && <p className="sv-small sv-tile-note">{note}</p>}
      </>
    );
  }
  const split = { ...config, settled: true };
  const panels = new Set(p.series.map((s) => s.panel)).size;
  return (
    <>
      <SeriesChart
        rows={rows}
        series={series}
        kind={p.split_grain ? null : p.split}
        grain={p.grain}
        shares={p.form === "stacked100"}
        marked={marked}
        name={name}
        config={split}
        left={p.left}
        caption={caption}
        measure={p.form === "stacked100" && measure ? t("chart.in_shares", { name: measure }) : p.split || p.series.length === 1 ? measure : panels === 1 && !look?.amounts && !p.series.some((s) => s.axis) ? allIn(p.series) : null}
        locale={locale}
        height={height * (1 + 0.35 * (panels - 1))}
        fill={fill}
        text={text}
      />
      {note && <p className="sv-small sv-tile-note">{note}</p>}
    </>
  );
}
