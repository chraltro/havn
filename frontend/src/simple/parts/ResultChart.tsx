import { useMemo } from "react";
import TimeChart from "../../charts/TimeChart";
import { useCopy } from "../context";
import { measured, period, sentence } from "../format";
import { ofOne } from "../chartLook";
import { columnLabel } from "../strings";
import { movedAt } from "../summary";
import type { Chart, Headline, Table } from "../types";
import Picture, { totalOfAll } from "./Picture";

function OverTime({ headline, name, line }: { headline: Headline; name: string; line: boolean }) {
  const { locale, t } = useCopy();
  const points = [...headline.periods].reverse();
  // The chart reads the period the figure above is about.
  const own = points.findIndex((p) => p[0] === headline.period);
  const against = useMemo(() => movedAt(locale, headline.periods, headline.grain, headline.unit), [locale, headline]);
  const [day, value] = points[own < 0 ? points.length - 1 : own];
  const next = own < 0 ? undefined : points[own + 1]?.[0].slice(0, 10);
  // Said for days, where an odd one makes the reader wonder whether something is missing.
  const said = headline.grain === "day" && points.length ? [["chart.gaps", points.filter((p) => p[1] === null).length], ["chart.below", points.filter((p) => (p[1] ?? 0) < 0).length]] as const : [];
  const chart = (
    <TimeChart
      points={points}
      form={line ? "line" : "columns"}
      grain={headline.grain}
      unit={headline.unit}
      marked={{ start: day.slice(0, 10), end: next ?? "9999-12-31" }}
      name={name}
      config={ofOne(headline.look, headline.metric)}
      // The figure above has said it, when it is about the same period.
      caption={value === null || own >= 0 ? undefined : t("chart.at", { period: sentence(period(locale, day, headline.grain)), value: measured(locale, value, headline.unit) })}
      against={against}
      locale={locale}
    />
  );
  const odd = said.filter(([, count]) => count > 0).map(([id, count]) => t(id, { count }));
  return odd.length ? <>{chart}<p className="sv-small sv-tile-note">{odd.join(" ")}</p></> : chart;
}

/** What the server drew the answer as: several numbers, a split, bars per name or shares; else its one number over time. */
export default function ResultChart({ headline, table, chart }: { headline: Headline | null; table: Table; chart: Chart | null }) {
  const { locale } = useCopy();
  if (!headline) return null;
  const { picture, periods } = headline;
  const label = table.columns.find((c) => c.name === headline.metric)?.label;
  const name = columnLabel(locale, headline.metric, label);
  if (picture) {
    // One bar alone has nothing to be held against.
    if (!picture.grain && picture.rows.length < 2) return null;
    const own = periods.findIndex((p) => p[0] === headline.period);
    const at = periods[own];
    return (
      <div className="sv-chart">
        <Picture
          picture={picture}
          look={headline.look}
          name={name}
          marked={at && !picture.split ? { start: at[0].slice(0, 10), end: periods[own - 1]?.[0].slice(0, 10) ?? "9999-12-31" } : null}
          // Bars of an answer over time are of the figure's own period.
          caption={!picture.grain && !picture.split_grain && picture.series.length === 1 && headline.grain && headline.period ? sentence(period(locale, headline.period, headline.grain)) : undefined}
          height={picture.form === "pie" ? 260 : undefined}
          total={totalOfAll(headline.of, headline.value)}
        />
      </div>
    );
  }
  if (periods.length < 2 || periods.every((p) => p[1] === null)) return null;
  return (
    <div className="sv-chart">
      <OverTime headline={headline} name={name.toLowerCase()} line={chart?.type === "line"} />
    </div>
  );
}
