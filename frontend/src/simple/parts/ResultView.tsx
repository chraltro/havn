import { useState, type ReactNode } from "react";
import { useCopy } from "../context";
import { cell, decimals, measured, period } from "../format";
import { headlineSentence } from "../summary";
import type { Chart, Check, Drill, DrillParams, Headline, Table } from "../types";
import { Caveat } from "./Basis";
import Change from "./Change";
import ChecksList from "./ChecksList";
import DataTable from "./DataTable";
import DrillPanel, { type DrillAt } from "./DrillPanel";
import ResultChart from "./ResultChart";

export function Figure({ headline }: { headline: Headline }) {
  const { locale, t } = useCopy();
  if (headline.value === null) return null;
  return (
    <p className="sv-figure">
      {measured(locale, headline.value, headline.unit)}
      {headline.period && <small> {t("figure.in", { period: period(locale, headline.period, headline.grain) })}</small>}
    </p>
  );
}

interface Props {
  title: string;
  headline: Headline | null;
  caveat?: string | null;
  table: Table;
  chart: Chart | null;
  checks: Check[];
  /** The drill query's parameters, or null for an answer without one. */
  drillParams: string[] | null;
  loadDrill: (params: DrillParams) => Promise<Drill>;
  /** What stands between the checks and the rows, which can be long. */
  children?: ReactNode;
}

/** An answer's number, checks, chart and rows: the same on the result step and the answer page. */
export default function ResultView({ title, headline, caveat, table, chart, checks, drillParams, loadDrill, children }: Props) {
  const { locale, t } = useCopy();
  const [at, setAt] = useState<DrillAt | null>(null);
  const measure = headline?.metric ?? chart?.y ?? null;
  const measureAt = table.columns.findIndex((c) => c.name === measure);
  // "period" is the drill's name for the answer's time column.
  const from = (drillParams ?? []).map((p) => {
    const name = p === "period" ? headline?.grain : p;
    return { param: p, at: table.columns.findIndex((c) => c.name === name && !c.hidden) };
  });
  const canOpen = (row: any[]) =>
    drillParams !== null &&
    measureAt >= 0 &&
    typeof row[measureAt] === "number" &&
    from.every((f) => f.at >= 0 && (row[f.at] !== null || f.param !== "period"));
  const open = (row: any[]) =>
    setAt({
      params: Object.fromEntries(from.map((f) => [f.param, row[f.at] === null ? null : String(row[f.at])])),
      value: row[measureAt],
      type: table.columns[measureAt].type,
      places: decimals(table.rows.map((r) => r[measureAt]), table.columns[measureAt].type),
      where: [...from]
        .sort((a, b) => a.at - b.at)
        .map((f) => cell(locale, row[f.at], table.columns[f.at]) || t("value.none"))
        .join(", "),
    });

  return (
    <>
      {headline && (
        <>
          <Figure headline={headline} />
          <p className="sv-cap">
            {headline.impossible ? t("figure.impossible") : headlineSentence(locale, headline, table.columns.map((c) => c.name))}
          </p>
        </>
      )}
      <Caveat text={caveat} />
      {headline?.comparison && <Change headline={headline} />}
      <section className="sv-section">
        <h2>{t("checks.title")}</h2>
        <ChecksList checks={checks} />
      </section>
      {children}
      <section className="sv-section sv-wide">
        <h2>{t("answer.rows")}</h2>
        {!headline?.impossible && <ResultChart headline={headline} table={table} chart={chart} />}
        {table.rows.some(canOpen) && <p className="sv-small sv-hint">{t("answer.drill_hint")}</p>}
        <DataTable table={table} label={title} openColumn={measure} canOpen={canOpen} onOpen={open} />
      </section>
      {at && <DrillPanel at={at} load={loadDrill} onClose={() => setAt(null)} />}
    </>
  );
}
