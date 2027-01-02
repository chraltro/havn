import { useEffect, useRef, useState, type ReactNode } from "react";
import { figureIn, figureOf } from "../figureLink";
import { ChartActions } from "../../charts/Card";
import type { Stop } from "../../charts/Frame";
import { Choose, Saving } from "../../charts/Held";
import { useCopy } from "../context";
import { columnLabel, noName, tr } from "../strings";
import { covers } from "../download";
import { nameBeside } from "../rowsOf";
import { cell, countedWord, decimals, isNumeric, isYesterday, measuredAs, numbered, period } from "../format";
import { checksSummary, figureText, headlineSentence, largest, afterFigure, movedText, budgetText, beginsWith, drawsNames, openedWith, openingLines, chartHolds, worthSaying } from "../summary";
import type { Over, Chart, Check, Drill, DrillParams, Explanation as Text, Headline, Table } from "../types";
import { Caveat } from "./Basis";
import Change from "./Change";
import ChecksSummary from "./ChecksSummary";
import AskCurrency from "./Currency";
import DataTable from "./DataTable";
import Download from "./Download";
import Late from "./Late";
import Opening from "./Opening";
import Explanation, { type OwnWords } from "./Explanation";
import Disclosure from "./Disclosure";
import DrillPanel, { type DrillAt } from "./DrillPanel";
import Mark from "./Mark";
import Method, { Assumed, byModel, type MethodOf } from "./Method";
import { wayName } from "../dashboards";
import ResultChart from "./ResultChart";
import Told from "./Told";

/** `live` where it is read when it is shown, so that yesterday is called that. */
export function Figure({ headline, live }: { headline: Headline; live?: boolean }) {
  const { locale } = useCopy();
  const shown = headline.value === null ? null : largest(locale, headline, measuredAs(locale, headline.look?.amounts, headline.unit));
  if (!shown) return null;
  const yesterday = live && headline.grain === "day" && headline.period && isYesterday(headline.period);
  const after = [yesterday && tr(locale, "figure.yesterday"), afterFigure(locale, headline, shown), headline.basis].filter(Boolean).join(", ");
  return (
    <p className={headline.lead ? "sv-figure sv-named" : "sv-figure"}>
      {shown.text}
      {after && <small> {after}</small>}
    </p>
  );
}

/** This far down a row is still seen where it stands. */
const SERIES = 24;

/** The rows of the period the answer is about first, when the table begins with another. The others keep their order. */
export function askedFirst(table: Table, headline: Headline | null): Table {
  const i = headline?.period ? table.columns.findIndex((c) => c.name === headline.grain) : -1;
  if (i < 0 || !table.rows.length) return table;
  const at = headline!.period!.slice(0, 10);
  const own = (row: any[]) => String(row[i]).slice(0, 10) === at;
  if (own(table.rows[0]) || !table.rows.some(own)) return table;
  // One row for each period is a series: it keeps its order, and the row is marked.
  if (table.rows.findIndex(own) < SERIES && new Set(table.rows.map((r) => String(r[i]))).size === table.rows.length) return { ...table, marked: table.rows.find(own) };
  return { ...table, rows: [...table.rows.filter(own), ...table.rows.filter((r) => !own(r))] };
}

/** Only the rows of the period the answer is about, when it is about names in one period and the table has others too. */
export function ofPeriod(table: Table, headline: Headline | null): Table | null {
  const p = headline?.picture;
  if (!p || !headline.period || headline.comparison || p.grain || p.split || p.x === headline.grain || table.totals || table.stops || table.at) return null;
  const i = table.columns.findIndex((c) => c.name === headline.grain);
  const at = headline.period.slice(0, 10);
  const rows = i < 0 ? [] : table.rows.filter((r) => String(r[i]).slice(0, 10) === at);
  return rows.length && rows.length < table.rows.length ? { ...table, rows, row_count: rows.length } : null;
}

interface Props {
  title: string;
  headline: Headline | null;
  /** The language model's text about the figure, and what may be done about it. */
  explained?: { text?: Text | null; writing?: boolean; onWrite?: () => void; own?: OwnWords };
  caveat?: string | null;
  /** What the card that led here said, when that is another figure. */
  onCard?: string | null;
  /** Which columns stand as stars, and what an administrator can do about it. */
  stars?: ReactNode;
  table: Table;
  /** The table as it may be in a file, when more than that is shown. */
  fileTable?: Table;
  chart: Chart | null;
  checks: Check[];
  against?: string[];
  /** The stretch of time the number is of. */
  time?: Over | null;
  /** Why the checks say nothing about the number right now. */
  checksState?: "running" | "stale" | null;
  /** How old the number is, under the line about its checks. */
  dated?: ReactNode;
  method: MethodOf;
  /** Stands first there: that the words are about an older calculation. */
  before?: ReactNode;
  /** Stands last, under how it is calculated. */
  last?: ReactNode;
  /** Whose numbers they are, for the name of the file. */
  company?: string | null;
  /** The form of the chart, where the reader may choose it. */
  shownAs?: { form: string; forms: string[]; busy?: boolean; saved?: boolean; change: (form: string) => void };
  /** The drill query's parameters, or null for an answer without one. */
  drillParams: string[] | null;
  /** The metrics whose numbers have rows behind them; the first one when nothing says it. */
  opens?: string[];
  loadDrill: (params: DrillParams, skip?: number, of?: string) => Promise<Drill>;
  /** The page's address with `figure` in it, which opens what is behind that one number. */
  addressOf?: (figure: string) => string;
  /** The `figure` the page was opened with. */
  figure?: string | null;
  /** Reads the page again once somebody has said which currency the amounts are in. */
  onCurrency?: () => void;
}

/** An answer, the same on the result step and the answer page: the number and what it means first, the rest on request. */
export default function ResultView({ title, company, headline, explained, caveat, onCard, stars, table, fileTable, chart, checks, against, time, checksState, dated, method, before, last, shownAs, drillParams, opens, loadDrill, addressOf, figure, onCurrency }: Props) {
  const { locale, t } = useCopy();
  const [at, setAt] = useState<DrillAt | null>(null);
  const [every, setEvery] = useState(false);
  const part = !!time && time.id !== "all";
  const holds = headline && chartHolds(locale, headline);
  const measure = headline?.metric ?? [chart?.y ?? []].flat()[0] ?? null;
  const measureAt = table.columns.findIndex((c) => c.name === measure);
  // "period" is the drill's name for the answer's time column.
  const from = (drillParams ?? []).map((p) => {
    const name = p === "period" ? headline?.grain : p;
    return { param: p, at: table.columns.findIndex((c) => c.name === name && !c.hidden) };
  });
  const opened = (opens ?? [measure]).filter((name) => name === measure || table.columns.some((c) => c.name === name && !c.hidden));
  const canOpen = (row: any[], name = measure) =>
    drillParams !== null &&
    measureAt >= 0 &&
    opened.includes(name) &&
    typeof row[table.columns.findIndex((c) => c.name === name)] === "number" &&
    from.every((f) => f.at >= 0 && (row[f.at] !== null || f.param !== "period"));
  const open = (row: any[], name = measure) => {
    const i = table.columns.findIndex((c) => c.name === name);
    const unit = name === headline?.metric ? headline?.unit : table.columns[i].unit;
    const said = from.map((f) => String(row[f.at]));
    setAt({
      params: Object.fromEntries(from.map((f) => [f.param, row[f.at] === null ? null : String(row[f.at])])),
      ...(name !== measure && name ? { of: name } : {}),
      value: row[i],
      unit,
      word: countedWord(columnLabel(locale, table.columns[i].name, table.columns[i].label), table.columns[i].type),
      type: table.columns[i].type,
      places: decimals(table.rows.map((r) => r[i]), table.columns[i], true),
      where: [...from]
        .sort((a, b) => a.at - b.at)
        .map((f) => [cell(locale, row[f.at], table.columns[f.at]) || noName(locale, table.columns[f.at].name, table.columns[f.at].label), nameBeside(locale, table, row, f.at)].filter((x, n) => x && (!n || !said.includes(x))))
        .map((x, n) => (x.length > 1 ? x.join(" ") : numbered(locale, x[0], table.columns[from[n].at])))
        .concat(name !== measure && name ? columnLabel(locale, name, table.columns[i].label) : [])
        .join(", "),
    });
  };

  // A link to a number opens the rows behind it, once the page has the number.
  const [gone, setGone] = useState(false);
  const followed = useRef(false);
  useEffect(() => {
    if (!figure || followed.current) return;
    followed.current = true;
    const { params, of } = figureOf(figure);
    const row = table.rows.find((r) => from.every((f) => f.param in params && f.at >= 0 && (r[f.at] === null ? null : String(r[f.at])) === params[f.param]) && canOpen(r, of ?? measure));
    if (row) open(row, of ?? measure);
    else setGone(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [figure]);

  /** The row of a name in the opening: the one with that name and that number. */
  const named = (r: { label: string; value: number }) => {
    const found = table.rows.filter((row) => row.includes(r.label));
    const at = table.columns.find((c, i) => isNumeric(c.type) && Math.abs(Number(found[0]?.[i]) - r.value) < 0.005)?.name;
    return found.length === 1 && at && canOpen(found[0], at) ? () => open(found[0], at) : undefined;
  };

  // The row behind a mark, when the mark stands for one row and no more.
  const behind = ({ raw }: Stop) => {
    if (raw === undefined) return [];
    const cut = (v: unknown) => (v === null || v === undefined ? "" : /^\d{4}-\d\d-\d\d/.test(String(v)) ? String(v).slice(0, 10) : String(v));
    const found = table.rows.filter((row) => canOpen(row) && from.some((f) => cut(row[f.at]) === cut(raw)));
    return found.length === 1 ? [{ label: t("answer.behind"), run: () => open(found[0]) }] : [];
  };

  const opening = openedWith(locale, headline);
  // Whoever sees none of the rows has nothing that was checked, and no list to open.
  const nothing = !!headline?.yours && !table.rows.length;
  // A table that begins with the names of the opening has what else is known of each too, so they are not listed twice.
  const inTable = !!opening && table.rows.length > 1 && beginsWith(askedFirst(table, headline).rows, opening);
  const inChart = !!opening && (chart?.type === "table" ? inTable : drawsNames(opening, headline?.picture));
  // What somebody has written of it goes before the page's own words.
  const theirs = explained?.text;
  // Who asked about one year gets the rows and the sum of that year first, and can ask for the rest.
  const asked = ofPeriod(table, headline);
  const listed = (asked && !every ? asked : null) ?? askedFirst(table, headline);
  const filed = (asked && !every ? ofPeriod(fileTable ?? table, headline) : null) ?? askedFirst(fileTable ?? table, headline);
  const rows = (
    <>
      {asked && (
        <label className="sv-shown-as sv-noprint">
          <span className="sv-small">{t("answer.rows_of")}</span>
          <select className="sv-btn sv-btn-row" value={every ? "every" : "asked"} onChange={(e) => setEvery(e.target.value === "every")}>
            <option value="asked">{period(locale, headline!.period!, headline!.grain!)}</option>
            <option value="every">{t("answer.rows_every")}</option>
          </select>
        </label>
      )}
      {table.rows.some((row) => canOpen(row)) && <p className="sv-small sv-hint sv-noprint">{t("answer.drill_hint")}</p>}
      <DataTable key={String(every)} table={listed} label={title} openColumn={opening ? table.columns.find((c) => isNumeric(c.type))?.name : measure} canOpen={canOpen} onOpen={open} asked={chart} amounts={headline?.look?.amounts} />
      <Download title={title} named={[covers(locale, listed, headline), company]} table={filed} about={[company, ...(opening ? openingLines(opening) : [headline && figureText(locale, headline)]), caveat, checks.length && !checksState ? checksSummary(locale, worthSaying(checks), against ?? [], part) : null]} />
    </>
  );
  // Someone who asked for a table gets it where the chart would stand, and not once more further down.
  const asTable = chart?.type === "table" && !headline?.impossible;

  /** The table is the picture, and it is folded: the way to another picture is with it. */
  const folded = chart?.type === "table" && !asTable && !headline?.impossible;
  const shownWays = (
    <>
      {shownAs && shownAs.forms.length > 1 && !headline?.impossible && table.rows.length > 0 && (
        <label className="sv-shown-as">
          <span className="sv-small">{t("tile.form")}</span>
          <Saving.Provider value={!!shownAs.busy}>
            <Choose className="sv-btn sv-btn-row" value={shownAs.form} disabled={shownAs.busy} onChange={(e) => shownAs.change(e.target.value)}>
              {shownAs.forms.map((f) => (
                <option key={f} value={f}>
                  {wayName(f, t, shownAs.forms)}
                </option>
              ))}
            </Choose>
          </Saving.Provider>
        </label>
      )}
      {shownAs?.saved && (
        <p className="sv-small sv-hint" role="status">
          {t("answer.form_saved")}
        </p>
      )}
      {(shownAs?.form === "pie" || shownAs?.form === "donut") && headline?.picture && headline.picture.form !== "pie" && !headline.impossible && (
        <p className="sv-small sv-hint">{t("tile.no_pie")}</p>
      )}
    </>
  );

  const notThere = gone && (
    <p className="sv-line" role="status">
      <Mark tone="warn" />
      <span>{t("drill.gone")}</span>
    </p>
  );
  const moved = headline && !opening && movedText(locale, headline);
  const budget = headline && !opening && budgetText(locale, headline);
  return (
    <>
      {notThere}
      {headline && (
        <>
          {!opening && <Figure headline={headline} live />}
          {headline.late && <Late of={headline.late} />}
          {moved && <p className="sv-small sv-moved">{moved}</p>}
          {!opening && headline.left && <p className="sv-small sv-moved">{headline.left}</p>}
          {budget && <p className="sv-small sv-moved">{budget}</p>}
          {onCard && <p className="sv-small sv-on-card">{t("figure.pressed", { value: onCard })}</p>}
          {headline.impossible ? (
            <p className="sv-cap">{t("figure.impossible")}</p>
          ) : opening ? (
            <>
              <Opening of={opening} label={title} onOpen={named} bare={inChart} time={headline?.period && headline.grain ? period(locale, headline.period, headline.grain) : null} />
              {(theirs || explained?.onWrite || explained?.writing || explained?.own?.open) && <Explanation {...explained} fallback={null} />}
            </>
          ) : (
            <Explanation {...explained} fallback={headlineSentence(locale, headline, table.columns.map((c) => c.name))} />
          )}
          {!opening && <Told of={headline.told} className="sv-small sv-moved" said={!theirs} />}
        </>
      )}
      {headline?.asks_currency && onCurrency && <AskCurrency onSaved={onCurrency} />}
      {headline?.yours && table.rows.length > 0 && <p className="sv-small">{headline.yours}</p>}
      <Caveat text={caveat} />
      {stars}
      {!folded && shownWays}
      {asTable ? <div className="sv-chart">{rows}</div> : !headline?.impossible && (
        <ChartActions.Provider value={behind}>
          <ResultChart headline={headline} table={table} chart={chart} title={title} />
        </ChartActions.Provider>
      )}
      {headline?.covers && <p className="sv-small">{headline.covers}</p>}
      {holds && <p className="sv-small sv-hint">{holds}</p>}
      {headline?.comparison && <Change headline={headline} />}
      <div className="sv-folds">
        <div>
          {!nothing && <ChecksSummary checks={checks} against={against} state={checksState} mended={method.put_right} part={part} />}
          {dated && <div className="sv-small sv-dated">{dated}</div>}
        </div>
        {!asTable && !nothing && (
          // Without a figure above, the rows are the answer.
          <Disclosure key={String(!!shownAs?.saved)} label={t("answer.rows")} openLabel={t("answer.rows_close")} open={!headline || headline.value === null || (!!shownAs?.saved && chart?.type === "table")}>
            {folded && shownWays}
            {rows}
          </Disclosure>
        )}
        <Assumed of={method} />
        <Disclosure label={t("answer.how")}>
          {before}
          <Method of={byModel(method) ? { ...method, assumptions: undefined } : method} />
          {last}
        </Disclosure>
      </div>
      {at && <DrillPanel at={at} load={loadDrill} onClose={() => setAt(null)} address={addressOf?.(figureIn(at))} />}
    </>
  );
}
