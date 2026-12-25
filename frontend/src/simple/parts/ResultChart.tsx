import Bars from "../../charts/Bars";
import TimeChart from "../../charts/TimeChart";
import { useCopy } from "../context";
import { measured, period, sentence, whole } from "../format";
import { columnLabel } from "../strings";
import type { Chart, Headline, Table } from "../types";

const TOP = 10;

function OverTime({ headline, name, line }: { headline: Headline; name: string; line: boolean }) {
  const { locale, t } = useCopy();
  const points = [...headline.periods].reverse();
  // The chart reads the period the figure above is about.
  const own = points.findIndex((p) => p[0] === headline.period);
  const [day, value] = points[own < 0 ? points.length - 1 : own];
  const next = own < 0 ? undefined : points[own + 1]?.[0].slice(0, 10);
  return (
    <TimeChart
      points={points}
      form={line ? "line" : "columns"}
      grain={headline.grain}
      unit={headline.unit}
      marked={{ start: day.slice(0, 10), end: next ?? "9999-12-31" }}
      name={name}
      // The figure above has said it, when it is about the same period.
      caption={value === null || own >= 0 ? undefined : t("chart.at", { period: sentence(period(locale, day, headline.grain)), value: measured(locale, value, headline.unit) })}
      locale={locale}
    />
  );
}

function Largest({ table, chart }: { table: Table; chart: Chart }) {
  const { locale, t } = useCopy();
  const label = table.columns.findIndex((c) => c.name === chart.x);
  const value = table.columns.findIndex((c) => c.name === chart.y);
  if (label < 0 || value < 0) return null;
  const rows = table.rows
    .filter((r) => typeof r[value] === "number")
    .sort((a, b) => b[value] - a[value])
    .slice(0, TOP);
  if (rows.length < 2) return null;
  const { name, label: named } = table.columns[value];
  return (
    <Bars
      rows={rows.map((r) => [r[label] === null ? null : String(r[label]), r[value]])}
      name={columnLabel(locale, name, named)}
      locale={locale}
      note={table.row_count > rows.length ? t("chart.top", { shown: rows.length, total: whole(locale, table.row_count) }) : undefined}
    />
  );
}

/** One series: over time when the answer has periods, else the largest rows. */
export default function ResultChart({ headline, table, chart }: { headline: Headline | null; table: Table; chart: Chart | null }) {
  const { locale } = useCopy();
  if (headline && headline.periods.length > 1) {
    if (headline.periods.every((p) => p[1] === null)) return null;
    const label = table.columns.find((c) => c.name === headline.metric)?.label;
    const name = columnLabel(locale, headline.metric, label).toLowerCase();
    return (
      <div className="sv-chart">
        <OverTime headline={headline} name={name} line={chart?.type === "line"} />
      </div>
    );
  }
  if (!chart || headline?.grain) return null;
  return (
    <div className="sv-chart">
      <Largest table={table} chart={chart} />
    </div>
  );
}
