import { useMemo, useState, type ReactNode } from "react";
import Bars from "../../charts/Bars";
import Chart from "../../charts/Chart";
import SeriesChart from "../../charts/SeriesChart";
import { restColor } from "../../charts/style";
import { word as say } from "../../charts/words";
import { inPairs } from "../../charts/columns";
import { addsUp, places, sizeOf, unsaid } from "../../charts/rounding";
import type { ChartConfig } from "../../charts/types";
import { periodText } from "../../charts/format";
import { useCopy } from "../context";
import { cellUnit, headingOf, measured, sentence, whole, withUnit, wordOf } from "../format";
import { CountedIn } from "../../charts/Tooltip";
import { ofSeveral } from "../chartLook";
import { columnLabel, noName } from "../strings";
import { whichOf } from "../summary";
import type { Column, FigureOf, Picture as PictureData } from "../types";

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
  const said: string[] = (p.gaps ?? []).map((g) => t("chart.not_drawn", { name: columnLabel(locale, g.metric, g.label) }));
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

/** Why the chart is another than the one somebody chose. */
export function NotAs({ of }: { of: PictureData }) {
  const { t } = useCopy();
  return of.not_as ? <p className="sv-tile-apart">{t(`tile.no_${of.not_as}`)}</p> : null;
}

/** The chart, and where it has room for only some of the names, a way to all of them as a list of bars. */
export default function Picture(props: Props) {
  const { locale, t } = useCopy();
  const { picture: p } = props;
  const [open, setOpen] = useState(false);
  // Several numbers in one chart have a name and a unit each.
  const [one] = p.series;
  const alone = one && p.series.every((s) => s.metric === one.metric);
  const counted = alone ? wordOf(columnLabel(locale, one.metric, one.label), one.unit, one.type) : null;
  const inWord = (chart: ReactNode) => (
    <>
      <NotAs of={p} />
      <CountedIn.Provider value={counted}>{chart}</CountedIn.Provider>
    </>
  );
  if (!p.all?.rows.length) return inWord(<Drawn {...props} />);
  const every: PictureData = { ...p.all, kind: p.all.form === p.form ? p.kind : undefined };
  const count = p.split && (p.names ?? 0) <= (p.shown ?? 0) ? p.along : p.names;
  return (
    <>
      {inWord(<Drawn {...props} picture={open ? every : p} marked={open ? null : props.marked} />)}
      <button type="button" className="sv-textlink sv-small sv-noprint" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? t("home.open_fewer") : t("chart.all", { count: whole(locale, count ?? p.all.rows.length) })}
      </button>
    </>
  );
}

/** A chart of more than one number over time: several of them, a split, bars per name, or shares of a whole. */
function Drawn({ picture: p, name, look, marked, caption, measure, height = 240, fill, text, total }: Props) {
  const { locale, t } = useCopy();
  const first = p.series[0];
  const word = first && wordOf(columnLabel(locale, first.metric, first.label), null, first.type);
  const others = { total: p.form === "bars" ? total : null, drawn: p.rows.map((r) => r[1]), unit: first?.unit, word, amounts: look?.amounts };
  const { note, alone } = { note: useLeftOut(p, others), alone: p.form === "pie" ? p.rows.filter((r) => r[1]) : [] };
  const series = useMemo(
    () =>
      p.series.map((s) => ({
        name: s.rest
          ? t("chart.other")
          : p.split
            ? s.name === null
              ? noName(locale, p.split)
              : p.split_grain
                ? periodText(locale, s.name, p.split_grain)
                : String(s.name)
            : columnLabel(locale, s.metric, s.label),
        unit: s.unit,
        panel: s.panel,
        mark: s.mark === "slice" ? ("column" as const) : p.kind === "area" ? ("area" as const) : s.mark,
        rest: s.rest,
        axis: s.axis,
      })),
    [p, locale, t],
  );
  const rows = useMemo(
    // A missing name stays null: the chart writes the word for it, and a press on it asks for the rows without a name.
    () => p.rows.map(([at, ...values], i): [string | null, ...(number | null)[]] => [at !== null ? String(at) : p.rest && i === p.rows.length - 1 ? t("chart.other") : null, ...values]),
    [p, t],
  );
  const places = useMemo(() => rows.map(([at, ...values]): [string, ...(number | null)[]] => [at ?? "", ...values]), [rows]);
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
          type={p.kind ?? "pie"}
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
          unit={series[0].unit}
          locale={locale}
          height={height}
          fill={fill}
          text={text}
          print={680}
        />
        {alone.length === 1 && <p className="sv-small sv-tile-note">{t("chart.one_slice", { name: alone[0][0] ?? noName(locale, p.x ?? undefined) })}</p>}
        {note && <p className="sv-small sv-tile-note">{note}</p>}
      </>
    );
  if (p.form === "bars" && p.kind)
    return (
      <>
        <Chart
          type={p.kind}
          // What a column is called says whether 0301 is a municipality or a postcode.
          named={p.kind === "map" ? p.x : undefined}
          columns={["", series[0].name]}
          rows={rows.map((r) => r.slice(0, 2))}
          x={0}
          y={[1]}
          config={pie}
          rest={rest}
          left={p.left}
          name={name}
          measure={caption ?? measure ?? null}
          unit={series[0].unit}
          locale={locale}
          height={height}
          fill={fill}
          text={text}
          print={680}
        />
        {note && <p className="sv-small sv-tile-note">{note}</p>}
      </>
    );
  if (p.form === "bars") {
    const alike = series.filter((s) => s.panel === 0).length;
    if (series.length === 1 || alike < series.length) {
      // Four more numbers after every name are a table, which the answer has.
      const others = series.slice(1, series.length > 4 ? 2 : undefined);
      // The currency stands with the name, once, and the other units after each number.
      const [first, ...beside] = [series[0], ...others].map((s) => headingOf(locale, { name: s.name, label: s.name, unit: cellUnit(s.unit) ? null : s.unit } as Column));
      const all = others.map((_, i) => p.rows.flatMap((r) => (r[i + 2] === null ? [] : [r[i + 2] as number])));
      // Each in a column of its own, where there is room to say over it what it is.
      const apart = (said: string[]) => (caption ? said.join(" · ") : said);
      return (
        <Bars
          rows={rows.map((r) => [r[0], r[1]])}
          under={p.beside}
          aside={others.length ? p.rows.map(([, , ...values]) => apart(others.map((s, i) => (values[i] === null ? "" : measured(locale, values[i], cellUnit(s.unit), all[i]))))) : undefined}
          heads={others.length && !caption ? [first, ...beside] : undefined}
          caption={caption ?? (others.length ? t("chart.beside", { first, others: beside.join(", ") }) : undefined)}
          // Eight times "dager" says no more than once in the figure above.
          unit={unsaid(series[0].unit)}
          color={config?.seriesColors?.[series[0].name] ?? (Array.isArray(config?.palette) ? config.palette[0] : undefined)}
          colors={config?.seriesColors}
          scaled={config?.valueColors}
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
  if (p.kind === "heatmap")
    return (
      <>
        <Chart
          type={p.kind}
          columns={["", p.x ?? "", series[0].name]}
          rows={inPairs(series.map((s) => s.name), rows)}
          config={{ ...config, readAs: { "": "category" } }}
          name={name}
          measure={caption ?? measure ?? null}
          unit={first.unit}
          locale={locale}
          height={height}
          fill={fill}
          text={text}
          print={680}
        />
        {note && <p className="sv-small sv-tile-note">{note}</p>}
      </>
    );
  const split = { ...config, settled: true };
  const panels = new Set(p.series.map((s) => s.panel)).size;
  return (
    <>
      <SeriesChart
        rows={places}
        series={series}
        kind={p.split_grain ? null : p.split}
        grain={p.grain}
        shares={p.form === "stacked100"}
        areas={p.kind === "stacked_area"}
        marked={marked}
        name={name}
        config={split}
        left={p.left}
        caption={caption}
        measure={p.form === "stacked100" && measure ? say(locale, "in_shares", { name: measure }) : p.split || p.series.length === 1 ? measure : panels === 1 && !look?.amounts && !p.series.some((s) => s.axis) ? allIn(p.series) : null}
        locale={locale}
        height={height * (1 + 0.35 * (panels - 1))}
        fill={fill}
        text={text}
      />
      {note && <p className="sv-small sv-tile-note">{note}</p>}
    </>
  );
}
