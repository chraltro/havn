import { useMemo } from "react";
import Bars from "../../charts/Bars";
import Chart from "../../charts/Chart";
import SeriesChart from "../../charts/SeriesChart";
import { restColor } from "../../charts/style";
import type { ChartConfig } from "../../charts/types";
import { periodText } from "../../charts/format";
import { useCopy } from "../context";
import { measured, sentence, whole } from "../format";
import { ofSeveral } from "../chartLook";
import { columnLabel } from "../strings";
import { whichOf } from "../summary";
import type { Picture as PictureData } from "../types";

interface Props {
  picture: PictureData;
  /** What the numbers are, for a reader who cannot see the chart. */
  name: string;
  look?: ChartConfig | null;
  /** The period the page is about, when time stands along the axis. */
  marked?: { start: string; end: string } | null;
  caption?: string;
  height?: number;
  fill?: boolean;
  text?: number;
}

/** What is not shown, or shown as one: "De 6 største av 20. Resten er lagt sammen som Andre." */
export function useLeftOut(p: Pick<PictureData, "names" | "shown" | "order"> & Partial<PictureData>): string | undefined {
  const { locale, t } = useCopy();
  const top = (order: "asc" | "desc" | "own" | "last", shown: number, total: number, ends?: PictureData["ends"]) =>
    sentence(t("chart.top", { which: whichOf(locale, order, shown, ends), total: whole(locale, total) }));
  const by = p.sorted_label && t("chart.sorted", { by: p.sorted_label.toLowerCase() });
  const said: string[] = [];
  if (p.names && p.shown && p.names > p.shown) {
    const most = top(p.split_order ?? p.order, p.shown, p.names, p.split ? null : p.ends);
    said.push(p.rest || p.series?.some((s) => s.rest) ? t("chart.rest", { top: most }) : most);
  }
  if (p.along && p.along_shown && p.along > p.along_shown) said.push(p.picked ? t("chart.picked", { shown: p.along_shown, total: whole(locale, p.along) }) : top(p.order, p.along_shown, p.along, p.ends));
  if (by) said.push(by);
  return said.length ? said.map((s, i) => (i < said.length - 1 && !s.endsWith(".") ? `${s}.` : s)).join(" ") : undefined;
}

/** A chart of more than one number over time: several of them, a split, bars per name, or shares of a whole. */
export default function Picture({ picture: p, name, look, marked, caption, height = 240, fill, text }: Props) {
  const { locale, t } = useCopy();
  const { note, alone } = { note: useLeftOut(p), alone: p.form === "pie" ? p.rows.filter((r) => r[1]) : [] };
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
  const other = t("chart.other");
  const rest = p.rest || p.series.some((s) => s.rest) ? other : null;
  const pie = useMemo(() => ({ ...config, seriesColors: { [other]: restColor(config ?? {}, other), ...config?.seriesColors }, settled: true, adds: p.adds, whole: p.whole }), [config, other, p]);
  if (p.form === "pie")
    return (
      <>
        <Chart
          type="pie"
          columns={["", series[0].name]}
          rows={rows}
          x={0}
          y={[1]}
          config={pie}
          rest={rest}
          left={p.left}
          name={name}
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
      const others = series.slice(1);
      const all = others.map((_, i) => p.rows.flatMap((r) => (r[i + 2] === null ? [] : [r[i + 2] as number])));
      return (
        <Bars
          rows={rows.map((r) => [r[0], r[1]])}
          aside={others.length ? p.rows.map(([, , ...values]) => others.map((s, i) => (values[i] === null ? "" : measured(locale, values[i], s.unit, all[i]))).join(", ")) : undefined}
          caption={caption ?? (others.length ? t("chart.beside", { first: series[0].name, others: others.map((s) => s.name).join(", ") }) : undefined)}
          // Eight times "dager" says no more than once in the figure above.
          unit={series[0].unit === "%" ? "%" : null}
          color={config?.seriesColors?.[series[0].name] ?? (Array.isArray(config?.palette) ? config.palette[0] : undefined)}
          colors={config?.seriesColors}
          lines={config?.referenceLines}
          textSize={config?.textSize}
          adds={p.adds}
          whole={p.whole}
          rest={rest}
          left={p.left}
          name={name}
          locale={locale}
          note={note}
        />
      );
    }
    return (
      <>
        <Chart
          type="hbar"
          columns={["", ...series.slice(0, alike).map((s) => s.name)]}
          rows={rows.map((r) => r.slice(0, alike + 1))}
          x={0}
          y={series.slice(0, alike).map((_, i) => i + 1)}
          config={pie}
          rest={rest}
          left={p.left}
          name={name}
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
        grain={p.grain}
        shares={p.form === "stacked100"}
        marked={marked}
        name={name}
        config={split}
        left={p.left}
        caption={caption}
        locale={locale}
        height={height * (1 + 0.35 * (panels - 1))}
        fill={fill}
        text={text}
      />
      {note && <p className="sv-small sv-tile-note">{note}</p>}
    </>
  );
}
