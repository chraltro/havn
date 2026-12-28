import { useState, type ReactNode } from "react";
import { ChartActions } from "../../charts/Card";
import type { Stop } from "../../charts/Frame";
import { useCopy } from "../context";
import type { StringId } from "../strings";
import { fileName, saveFile, tableFile } from "../download";
import { cell, covered, dateText, decimals, measured, period, whole } from "../format";
import { figureOf, headlineSentence, unfinishedText } from "../summary";
import type { Chart, Check, Drill, DrillParams, Explanation as Text, Headline, Table } from "../types";
import { Caveat } from "./Basis";
import Button from "./Button";
import Change from "./Change";
import ChecksSummary from "./ChecksSummary";
import DataTable from "./DataTable";
import Explanation from "./Explanation";
import Disclosure from "./Disclosure";
import DrillPanel, { type DrillAt } from "./DrillPanel";
import Method, { type MethodOf } from "./Method";
import ResultChart from "./ResultChart";

export function Figure({ headline }: { headline: Headline }) {
  const { locale, t } = useCopy();
  const shown = headline.value === null ? null : figureOf(locale, headline.value, headline.of);
  if (!shown) return null;
  const at = headline.period && t("figure.in", { period: covered(locale, headline.period, headline.grain, headline.span) });
  return (
    <p className="sv-figure">
      {measured(locale, shown.value, headline.unit)}
      {(at || shown.said) && <small> {[shown.said, at].filter(Boolean).join(" ")}</small>}
      {headline.as_of && <small> {t("report.as_of", { when: dateText(locale, headline.as_of) })}</small>}
    </p>
  );
}

interface Props {
  title: string;
  headline: Headline | null;
  /** The language model's text about the figure, and what may be done about it. */
  explained?: { text?: Text | null; writing?: boolean; onWrite?: () => void };
  caveat?: string | null;
  table: Table;
  chart: Chart | null;
  checks: Check[];
  against?: string[];
  /** Why the checks say nothing about the number right now. */
  checksState?: "running" | "stale" | null;
  /** How old the number is, under the line about its checks. */
  dated?: ReactNode;
  method: MethodOf;
  /** Stands last, under how it is calculated. */
  last?: ReactNode;
  /** The form of the chart, where the reader may choose it. */
  shownAs?: { form: string; forms: string[]; busy?: boolean; change: (form: string) => void };
  /** The drill query's parameters, or null for an answer without one. */
  drillParams: string[] | null;
  loadDrill: (params: DrillParams) => Promise<Drill>;
}

/** An answer, the same on the result step and the answer page: the number and what it means first, the rest on request. */
export default function ResultView({ title, headline, explained, caveat, table, chart, checks, against, checksState, dated, method, last, shownAs, drillParams, loadDrill }: Props) {
  const { locale, t } = useCopy();
  const [at, setAt] = useState<DrillAt | null>(null);
  const measure = headline?.metric ?? [chart?.y ?? []].flat()[0] ?? null;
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

  // The row behind a mark, when the mark stands for one row and no more.
  const behind = ({ raw }: Stop) => {
    if (raw === undefined) return [];
    const cut = (v: unknown) => (v === null || v === undefined ? "" : /^\d{4}-\d\d-\d\d/.test(String(v)) ? String(v).slice(0, 10) : String(v));
    const found = table.rows.filter((row) => canOpen(row) && from.some((f) => cut(row[f.at]) === cut(raw)));
    return found.length === 1 ? [{ label: t("answer.behind"), run: () => open(found[0]) }] : [];
  };

  const rows = (
    <>
      {table.rows.some(canOpen) && <p className="sv-small sv-hint">{t("answer.drill_hint")}</p>}
      <DataTable table={table} label={title} openColumn={measure} canOpen={canOpen} onOpen={open} asked={chart} />
      {table.rows.length > 0 && (
        <p className="sv-after-table">
          <Button small onClick={() => saveFile(fileName(title), tableFile(locale, table))}>
            {t("answer.download")}
          </Button>
          <span className="sv-small sv-hint">{t(table.truncated ? "answer.download_some" : "answer.download_hint", { rows: whole(locale, table.rows.length) })}</span>
        </p>
      )}
    </>
  );
  // Someone who asked for a table gets it where the chart would stand, and not once more further down.
  const asTable = chart?.type === "table" && !headline?.impossible;

  return (
    <>
      {headline && (
        <>
          <Figure headline={headline} />
          {headline.impossible ? (
            <p className="sv-cap">{t("figure.impossible")}</p>
          ) : (
            <Explanation {...explained} fallback={headlineSentence(locale, headline, table.columns.map((c) => c.name))} />
          )}
        </>
      )}
      <Caveat text={caveat} />
      {shownAs && shownAs.forms.length > 1 && !headline?.impossible && (
        <label className="sv-shown-as">
          <span className="sv-small">{t("tile.form")}</span>
          <select className="sv-btn sv-btn-row" value={shownAs.form} disabled={shownAs.busy} onChange={(e) => shownAs.change(e.target.value)}>
            {shownAs.forms.map((f) => (
              <option key={f} value={f}>
                {t(`form.${f}` as StringId)}
              </option>
            ))}
          </select>
        </label>
      )}
      {shownAs?.form === "pie" && headline?.picture && headline.picture.form !== "pie" && !headline.impossible && (
        <p className="sv-small sv-hint">{t("tile.no_pie")}</p>
      )}
      {asTable ? <div className="sv-chart">{rows}</div> : !headline?.impossible && (
        <ChartActions.Provider value={behind}>
          <ResultChart headline={headline} table={table} chart={chart} />
        </ChartActions.Provider>
      )}
      {headline?.covers && <p className="sv-small">{headline.covers}</p>}
      {headline?.unfinished && !headline.covers && <p className="sv-small sv-hint">{unfinishedText(locale, headline.unfinished, headline.grain)}</p>}
      {headline?.comparison && <Change headline={headline} />}
      <div className="sv-folds">
        <div>
          <ChecksSummary checks={checks} against={against} state={checksState} />
          {dated && <div className="sv-small sv-dated">{dated}</div>}
        </div>
        {!asTable && (
          // Without a figure above, the rows are the answer.
          <Disclosure label={t("answer.rows")} openLabel={t("answer.rows_close")} open={!headline || headline.value === null}>
            {rows}
          </Disclosure>
        )}
        <Disclosure label={t("answer.how")}>
          <Method of={method} />
          {last}
        </Disclosure>
      </div>
      {at && <DrillPanel at={at} load={loadDrill} onClose={() => setAt(null)} />}
    </>
  );
}
