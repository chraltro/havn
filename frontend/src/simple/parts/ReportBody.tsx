import { measureOf } from "../../charts/measure";
import { memo, useEffect, useId, useMemo, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { agreed, counted, drawsNames, heldText, movedAt, saidAlready } from "../summary";
import TimeChart from "../../charts/TimeChart";
import { CountedIn } from "../../charts/Tooltip";
import { PrintedSize } from "../../charts/useSize";
import { useCopy } from "../context";
import { nameBeside } from "../rowsOf";
import { cell, cellUnit, countedWord, dateText, dayBefore, decimals, difference, follows, measured, measuredAs, moment, monthsIn, percent, period, sentence, span, when, within, wordOf } from "../format";
import { reducedMotion } from "../motion";
import { ofOne } from "../chartLook";
import { columnLabel, tr, type StringId } from "../strings";
import type { Locale, ReportContent, ReportPeriod, ReportSection, ReportWords } from "../types";
import { Caveat } from "./Basis";
import Button from "./Button";
import ChecksSummary from "./ChecksSummary";
import DataTable from "./DataTable";
import type { DrillAt } from "./DrillPanel";
import Heading from "./Heading";
import Link from "./Link";
import Logo, { LogoPicture } from "./Logo";
import Mark from "./Mark";
import Opening from "./Opening";
import Picture from "./Picture";
import Samples from "./Samples";
import ReportEnd from "./ReportEnd";
import ReportTune, { type Tune } from "./ReportTune";
import TableScroll from "./TableScroll";
import { TileBody, TileNotes } from "./Tile";

const CAPTION: Record<string, StringId> = {
  month: "report.chart_month",
  quarter: "report.chart_quarter",
  year: "report.chart_year",
};
export const SUMMARY_MAX = 10_000;
export const COMMENT_MAX = 5_000;
const NOTE_MAX = 300;
/** From this many parts a reader is helped by a list of them. */
const CONTENTS_FROM = 4;

/** The box at the top. The others are called by their answer's slug. */
export const SUMMARY = "@summary";

export interface Writer {
  change: (box: string, text: string) => void;
  /** Present when the language model can be asked for a text for one box. */
  propose?: (box: string) => void;
  /** The language model is writing. */
  writing: boolean;
  /** What is another number than when the report was last prepared, for the figures a box is written from. */
  moved?: (box: string) => string[];
  /** Choose what a part shows, and write beside a line in its table. */
  tune: Tune;
  note: (slug: string, key: string, text: string) => void;
}

interface WritingProps {
  box: string;
  label: string;
  named?: string;
  text: string;
  about: ReportWords;
  max: number;
  write: Writer;
}

/**
 * A field to write in; on paper only the words are left. A draft by the
 * language model fills an empty field and is a suggestion under one with words
 * in it. Until a person takes it, it is on no paper.
 */
function Writing({ box, label, named, text, about, max, write }: WritingProps) {
  const { locale, t } = useCopy();
  const id = useId();
  const { draft, outdated, skipped } = about;
  const own = !!text.trim();
  const onChange = (v: string) => write.change(box, v);
  const by = draft && (
    <span id={`${id}by`}>
      {t(own ? "drafts.suggested" : "drafts.by", { who: draft.by ?? t("explain.model"), when: when(locale, draft.written_at) })}
    </span>
  );
  return (
    <div className="sv-field sv-writing">
      <label htmlFor={id} className="sv-noprint">
        {label}
      </label>
      <textarea
        id={id}
        className="sv-noprint"
        aria-label={named}
        aria-describedby={draft && !own ? `${id}by` : undefined}
        rows={3}
        maxLength={max}
        value={own || !draft ? text : draft.text}
        onChange={(e) => onChange(e.target.value)}
      />
      {draft && !own && (
        <div className="sv-draft sv-noprint">
          <p className="sv-small">{by}</p>
          <div className="sv-draft-choice">
            <Button small onClick={() => onChange(draft.text)}>
              {t("drafts.use")}
            </Button>
            <Button small kind="quiet" onClick={() => onChange("")}>
              {t("drafts.remove")}
            </Button>
          </div>
        </div>
      )}
      {draft && own && (
        <div className="sv-draft sv-draft-other sv-noprint">
          <p className="sv-small">{by}</p>
          <p className="sv-typed">{draft.text}</p>
          <div className="sv-draft-choice">
            <Button small onClick={() => onChange(draft.text)}>
              {t("drafts.replace")}
            </Button>
            <Button small onClick={() => onChange(text)}>
              {t("drafts.keep_mine")}
            </Button>
          </div>
        </div>
      )}
      {!draft && outdated && (
        <p className="sv-line sv-note sv-small sv-noprint">
          <Mark tone="warn" />
          <span>{t(own ? "drafts.outdated" : "drafts.outdated_draft")}</span>
        </p>
      )}
      {!draft && own && outdated && (write.moved?.(box).length ?? 0) > 0 && (
        <ul className="sv-moved sv-small sv-noprint">
          {write.moved!(box).map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      )}
      {!draft && !own && !outdated && skipped && <p className="sv-small sv-noprint">{t(`drafts.skipped_${skipped}`)}</p>}
      {!draft && (own || outdated) && write.propose && !write.writing && (
        <p className="sv-small sv-noprint">
          <button type="button" className="sv-textlink" onClick={() => write.propose!(box)}>
            {t("drafts.propose")}
          </button>
        </p>
      )}
      {own && (
        <div className="sv-printonly" aria-hidden="true">
          <Words label={label} text={text} />
        </div>
      )}
    </div>
  );
}

/** A number stays on one line, with what it is counted in. */
const unbroken = (text: string) => text.replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u00a0").replace(/(\d) (?=(?:kr|%|prosent|percent)(?![a-zæøå]))/gi, "$1\u00a0");

function Words({ label, text }: { label: string; text: string }) {
  return (
    <div className="sv-words">
      <p className="sv-small">{label}</p>
      <p className="sv-typed">{unbroken(text.trim())}</p>
    </div>
  );
}

/** The figure against the same in earlier periods: what it was, and the true difference, rounded. */
function Changes({ section }: { section: ReportSection }) {
  const { locale, t } = useCopy();
  const [unit, how] = [section.unit === "%" ? "%" : cellUnit(section.unit), section.look?.amounts];
  const points = unit === "%";
  const rows = (section.changes ?? []).map((c) => ({ ...c, name: sentence(span(locale, c.period)), moved: section.value! - c.value }));
  const values = [section.value!, ...rows.map((c) => c.value)];
  const shares = rows.filter(says).map((c) => c.percent!);
  return (
    <>
      <TableScroll label={t("report.compared")} columns={points ? 3 : 4}>
        <table className="sv-table sv-compare">
          <thead>
            <tr>
              <th scope="col">{t("report.compared")}</th>
              <th scope="col" className="sv-num">
                {t("report.was")}
              </th>
              <th scope="col" className="sv-num">
                {t("report.change")}
              </th>
              {!points && (
                <th scope="col" className="sv-num">
                  {t("report.percent")}
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.name}>
                <th scope="row">{c.name}</th>
                <td className="sv-num">{measured(locale, c.value, unit, values, how)}</td>
                <td className="sv-num">
                  {points ? t("report.points", { value: difference(locale, c.moved, values, "points", how) }) : difference(locale, c.moved, values, unit, how)}
                </td>
                {!points && (
                  <td className="sv-num">{says(c) ? percent(locale, c.percent!, shares, how) : <span title={t("report.no_percent")}>-<span className="sv-sr">{t("report.no_percent")}</span></span>}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      {rows.some((c) => !follows(section.value!, c.value, unit, how)) && <p className="sv-small sv-hint">{t("table.rounded")}</p>}
    </>
  );
}

/** What it became, what it was planned to be, and how far apart the two are. */
function Budget({ section, budget, name }: { section: ReportSection; budget: NonNullable<ReportSection["budget"]>; name: string }) {
  const { locale, t } = useCopy();
  const [unit, how] = [cellUnit(section.unit), section.look?.amounts];
  const actual = budget.actual ?? section.value!;
  const both = [actual, budget.value];
  const apart = actual - budget.value;
  const rows: [string, string][] = [
    [budget.label ?? name, measured(locale, actual, unit, both, how)],
    [t("report.budget"), measured(locale, budget.value, unit, both, how)],
    [t("report.deviation"), difference(locale, apart, both, unit, how)],
  ];
  if (budget.percent !== null) rows.push([t("report.deviation_percent"), percent(locale, budget.percent, [budget.percent], how)]);
  return (
    <>
      <TableScroll label={t("report.budget")} columns={2}>
        <table className="sv-table sv-compare">
          <thead className="sv-sr">
            <tr>
              <th scope="col">{t("report.budget")}</th>
              <th scope="col">{t("report.value")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, value]) => (
              <tr key={label}>
                <th scope="row">{sentence(label)}</th>
                <td className="sv-num">{value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      {budget.note && <p className="sv-small sv-hint">{budget.note}</p>}
      {!follows(actual, budget.value, unit, how) && <p className="sv-small sv-hint">{t("table.rounded")}</p>}
    </>
  );
}

/** A percentage from zero, from or to a loss, or of ten times as much says nothing. A report that is finished holds it still. */
const says = (c: { value: number; difference: number; percent: number | null }) =>
  c.percent !== null && c.value > 0 && c.value + c.difference >= 0 && Math.abs(c.percent) < 1000;

function Problem({ section, reported }: { section: ReportSection; reported: ReportPeriod }) {
  const { locale, t } = useCopy();
  const id =
    section.problem === "coarser"
      ? (`report.coarser_${section.grain === "year" ? "year" : "quarter"}` as const)
      : (`report.${section.problem!}` as const);
  return <p className="sv-cap">{t(id, { period: span(locale, reported) })}</p>;
}

/** What a table can hold and still stand beside its chart on paper. */
const [BESIDE_ROWS, BESIDE_COLUMNS] = [8, 3];

/** How large a chart is drawn on paper: with the width of the sheet, and with a table beside it. */
const [PAPER, PAPER_BESIDE] = [{ height: 140 }, { width: 400, height: 140 }];

/** The name that answers a question about which one it is: the first row of the table, unless the names are hidden here. */
function firstOf({ table, metric }: ReportSection): { label: string; value: number } | null {
  const at = table?.columns.findIndex((c) => c.name === metric) ?? -1;
  const [label, value] = [table?.rows[0]?.[0], table?.rows[0]?.[at]];
  return at > 0 && !table!.columns[0].hidden && label && typeof value === "number" ? { label: String(label), value } : null;
}

interface PartProps {
  section: ReportSection;
  reported: ReportPeriod;
  /** Its number in the report, where there is more than one. */
  number: number | null;
  write?: Writer;
  onOpen?: Opens;
  /** It stands beside others, and what is true of all of them is said once, under them. */
  together?: boolean;
}

/** Shows the rows behind the number at `at` in the part `slug`. */
export type Opens = (slug: string, at: DrillAt) => void;

/** What is asked for when the number in `name` of a row is pressed, or null where nothing can be opened. `row` is null for the figure over the table. */
function behind(locale: Locale, section: ReportSection, row: any[] | null, name: string): DrillAt | null {
  const { drill, table, metric } = section;
  if (!drill) return null;
  const was = drill.was[name];
  const of = was ? metric : name;
  if (!of || !drill.opens.includes(of)) return null;
  const columns = table?.columns ?? [];
  const at = columns.findIndex((c) => c.name === name);
  const value = row ? row[at] : section.value;
  if (typeof value !== "number") return null;
  const params: DrillAt["params"] = {};
  const where: string[] = [];
  for (const p of drill.params) {
    if (p === "period") {
      const day = was ?? drill.period;
      if (!day) return null;
      params[p] = day;
      continue;
    }
    const j = columns.findIndex((c) => c.name === p && !c.hidden);
    if (!row || j < 0) return null;
    params[p] = row[j] === null ? null : String(row[j]);
    where.push([cell(locale, row[j], columns[j]) || tr(locale, "value.none"), nameBeside(locale, table!, row, j)].filter(Boolean).join(" "));
  }
  const kind = columns[at];
  return { params, ...(of !== metric ? { of } : {}), value, unit: of === metric ? section.unit : kind?.unit, word: countedWord(columnLabel(locale, of, kind?.label ?? section.label ?? undefined), kind?.type), type: kind?.type ?? "DOUBLE", places: decimals([value], kind ?? { unit: section.unit }), where: where.concat(row && of !== metric ? columnLabel(locale, of, kind.label) : []).join(", ") };
}

const partId = (number: number) => `sv-part-${number}`;

/** Enter goes on to the line under, as in a sheet of numbers. */
function toNext(e: KeyboardEvent<HTMLInputElement>) {
  if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
  e.preventDefault();
  const all = [...(e.currentTarget.closest("table")?.querySelectorAll<HTMLInputElement>(".sv-line-note") ?? [])];
  all[all.indexOf(e.currentTarget) + (e.shiftKey ? -1 : 1)]?.focus();
}

/** The numbers of a part, line by line, with what is written beside each. `every`: somebody asked for all of them. */
function Lines({ section, write, onOpen, every }: { section: ReportSection; write?: Writer; onOpen?: Opens; every: boolean }) {
  const { locale, t } = useCopy();
  const { slug, table, notes, keys } = section;
  const beside = notes && {
    label: t("report.comment"),
    said: (i: number) => !!notes[i],
    cell: (i: number) =>
      write && keys ? (
        <>
          <input
            type="text"
            className="sv-line-note sv-noprint"
            aria-label={t("report.comment_to", { title: String(table!.rows[i][0] ?? "") })}
            maxLength={NOTE_MAX}
            value={notes[i] ?? ""}
            onChange={(e) => write.note(slug, keys[i], e.target.value)}
            onKeyDown={toNext}
          />
          <span className="sv-printonly">{notes[i]}</span>
        </>
      ) : (
        notes[i]
      ),
  };
  return (
    <DataTable
      still
      sortable
      canOpen={onOpen && ((row, name) => behind(locale, section, row, name) !== null)}
      onOpen={onOpen && ((row, name) => onOpen(slug, behind(locale, section, row, name)!))}
      printed={section.paper_rows !== false}
      amounts={section.look?.amounts}
      table={every ? { ...table!, ends: undefined, at: undefined } : table!}
      label={section.title}
      beside={beside}
    />
  );
}

/** A key figure from a dashboard. Several after each other stand side by side. */
const isFigure = (s: ReportSection) => s.kind === "tile" && s.tile?.form === "figure";

/** Some follow the period of the report and some do not: each of them says so itself. */
const mixed = (run: ReportSection[]) => run.some((s) => s.dated) && run.some((s) => !s.dated);

/** The parts in the order they are read, with key figures that follow each other together. */
function runs(sections: ReportSection[]): number[][] {
  const out: number[][] = [];
  sections.forEach((s, i) => {
    const last = out[out.length - 1];
    if (last && isFigure(s) && !s.new_page && isFigure(sections[last[0]])) last.push(i);
    else out.push([i]);
  });
  return out;
}

const Section = memo(function Section({ section, reported, number, write, onOpen, together }: PartProps) {
  const { locale, t } = useCopy();
  const { value = null, comment } = section;
  const name = columnLabel(locale, section.metric ?? "", section.label ?? undefined);
  // Reports from before the sections had a period of their own said when the data was loaded.
  const read = section.as_of ?? (section.period === undefined ? (section.loaded_at ?? section.built_at) : null);
  const about = section.period ?? reported;
  const asOf = section.kind === "as_of";
  const first = section.asks_which ? firstOf(section) : null;
  const when =
    asOf && !section.period
      ? read && (section.held ? heldText(locale, section) : t("report.as_of", { when: dateText(locale, read) }))
      : section.stands
        ? t("report.as_of", { when: dayBefore(locale, section.stands) })
        : within(locale, span(locale, about));
  const [every, setEvery] = useState(false);
  const opened = onOpen && !first && section.metric ? behind(locale, section, null, section.metric) : null;
  const against = useMemo(() => section.budget?.deviates ? undefined : movedAt(locale, section.chart?.points ?? [], section.chart?.grain, section.unit), [locale, section]);
  const drawn = section.picture?.form === "bars" && section.picture.rows.length > 1;
  const listed = !drawn || section.show_table;
  const [lines, bars] = [section.table?.rows.length ?? 0, section.picture?.rows.length ?? 0];
  const beyond = lines > bars;
  const say = measuredAs(locale, section.look?.amounts, section.unit);
  // A small table has room beside its chart on paper.
  const beside = listed && lines > 1 && lines <= BESIDE_ROWS && section.table!.columns.length <= BESIDE_COLUMNS && !section.notes?.some(Boolean) && !!(section.picture || section.chart);
  const notes: string[] = [];
  if (section.data_until) notes.push(t("report.data_until", { period: period(locale, section.data_until, "month") }));
  if (section.loaded_early) notes.push(t("report.loaded_early"));
  if (section.by_week) notes.push(t("report.by_week"));
  // On a draft the one who reads is the one it was read for.
  const none = !!write && !!section.limited && value === null;
  if (section.yours) notes.push(t("report.yours"));
  if (section.limited && !none) notes.push(t(write ? "report.limited_you" : "report.limited"));

  return (
    <section className={section.new_page ? "sv-answer sv-new-page" : "sv-answer"} id={number ? partId(number) : undefined}>
      <div className="sv-together">
        <h2 tabIndex={number ? -1 : undefined}>
          {number && `${number}. `}
          {section.title}
        </h2>
        {section.about && <p className="sv-small sv-about">{section.about}</p>}
        {section.problem ? (
          <Problem section={section} reported={about} />
        ) : section.tile ? (
          <>
            {!section.dated && !together && <p className="sv-small">{t("report.tile_undated")}</p>}
            <TileBody tile={section.tile} />
            <TileNotes tile={section.tile} />
            {section.tile.form === "table" && !!section.numbers && <p className="sv-tile-note">{t("report.rest_at_end")}</p>}
          </>
        ) : section.figure_off ? (
          when && <p className="sv-small">{sentence(when)}</p>
        ) : value === null ? (
          <p className="sv-cap">{none ? t("report.no_access") : asOf ? t("table.empty") : t("report.no_figure", { period: span(locale, about) })}</p>
        ) : section.opening ? (
          <Opening of={section.opening} label={section.title} bare={!section.problem && drawsNames(section.opening, section.picture)} />
        ) : (
          <p className={first ? "sv-figure sv-named" : "sv-figure"}>
            {first ? (
              first.label
            ) : opened ? (
              <button type="button" className="sv-cell" aria-label={t("table.open", { value: say(value) })} onClick={() => onOpen!(section.slug, opened)}>
                {say(value)}
              </button>
            ) : (
              say(value)
            )}
            {first ? (
              <small> {[section.unit?.trim() ? [section.called, say(first.value)].filter(Boolean).join(" ") : counted(say(first.value), section), when && !saidAlready([section.called ?? ""], when) && when, section.among].filter(Boolean).join(", ")}</small>
            ) : (
              <>
                {section.called && <small> {section.called}</small>}
                {when && !saidAlready([section.called ?? ""], when) && <small> {when}</small>}
              </>
            )}
          </p>
        )}
        {!section.problem && !section.opening && section.said && <p className="sv-cap">{section.said}</p>}
        {!section.problem && <Caveat text={section.caveat} />}
        {notes.map((n) => (
          <p key={n} className="sv-line sv-note">
            <Mark tone="warn" />
            <span>{n}</span>
          </p>
        ))}
        {!!section.changes?.length && <Changes section={section} />}
        {section.budget && <Budget section={section} budget={section.budget} name={name} />}
      </div>
      {write ? (
        <Writing
          box={section.slug}
          about={section}
          write={write}
          label={t("report.comment")}
          named={t("report.comment_to", { title: section.title })}
          text={comment}
          max={COMMENT_MAX}
        />
      ) : (
        comment.trim() && <Words label={t("report.comment")} text={comment} />
      )}
      <PrintedSize.Provider value={beside ? PAPER_BESIDE : PAPER}>
      <div className={beside ? "sv-chart-table sv-beside-paper" : "sv-chart-table"}>
      {!section.problem && section.picture && (section.picture.grain || section.picture.rows.length > 1) && (
        <div className="sv-chart">
          <Picture picture={section.picture} look={section.look} name={name} measure={section.picture.grain && !section.picture.split ? undefined : measureOf({ label: name, unit: section.unit, title: section.title, unitSaid: !section.opening && section.picture.form !== "bars" })} marked={section.picture.grain && !section.picture.split ? about : null} caption={section.picture.grain && !section.picture.split ? t(CAPTION[section.picture.grain] ?? "report.chart_month", { name, period: sentence(span(locale, about)) }) : undefined} height={176} total={section.table?.columns.some((c) => c.adds && c.name === section.metric) ? section.value : null} />
        </div>
      )}
      {!section.problem && section.chart && !section.picture?.grain && (
        <div className="sv-chart">
          <CountedIn.Provider value={wordOf(name, section.unit, section.table?.columns.find((c) => c.name === section.metric)?.type)}>
            <TimeChart
              {...section.chart}
              unit={section.unit}
              marked={about}
              name={name}
              config={ofOne(section.look, section.metric)}
              caption={t(CAPTION[section.chart.grain] ?? "report.chart_month", { name, period: sentence(span(locale, about)) })}
              against={against}
              locale={locale}
              height={176}
            />
          </CountedIn.Provider>
        </div>
      )}
      {/* The bars have their numbers written on them. */}
      {!section.problem && section.table && (listed || beyond) && (
        <>
          {!listed && !every && (
            <button type="button" className="sv-btn sv-btn-secondary sv-btn-row sv-noprint" onClick={() => setEvery(true)}>
              {t("table.all", { total: String(section.table.rows.length) })}
            </button>
          )}
          {(listed || every) && (
            <div className={listed ? "sv-short" : "sv-short sv-noprint"}>
              <Lines section={section} write={write} onOpen={onOpen} every={!listed && every} />
            </div>
          )}
        </>
      )}
      </div>
      </PrintedSize.Provider>
      {/* That nobody has checked it is for whoever writes the report, and not for its readers. */}
      {(section.checks.length > 0 || (!section.problem && write)) && !section.checks_off && (
        <div className={number && agreed(section.checks) ? "sv-together sv-checked sv-noprint" : "sv-together sv-checked"}>
          {section.checks.length ? (
            <ChecksSummary checks={section.checks} limits />
          ) : (
            <p className="sv-line sv-noprint">
              <Mark tone="wait" />
              <span>{t(section.kind === "tile" ? "report.not_checked_tile" : "report.not_checked")}</span>
            </p>
          )}
        </div>
      )}
      {write && <ReportTune section={section} first={number === 1 || number === null} tune={write.tune} />}
    </section>
  );
});

/** Whether the title says which period the report is for, so that nothing beside it has to. */
export const saysPeriod = (locale: Locale, { title, period }: Pick<ReportContent, "title" | "period">) => title.toLowerCase().includes(span(locale, period).toLowerCase());

/** What the report is called in a list of files. */
export const reportName = (locale: Locale, report: Pick<ReportContent, "title" | "company" | "period">) =>
  [report.title, !saysPeriod(locale, report) && span(locale, report.period), report.company].filter(Boolean).join(", ");

interface Props {
  report: ReportContent & { summary_text?: ReportWords | null };
  /** Whether the figures are frozen. */
  ready: boolean;
  /** Comes along with a link, whose reader cannot fetch it. */
  logo?: string | null;
  /** Present on a draft: the words can be changed. */
  write?: Writer;
  /** Opens the rows behind a number of a part, for a reader who is logged in. */
  onOpen?: Opens;
  /** What the screen has to say about the report, under its title. */
  children?: ReactNode;
}

/** `text` as a string in a style sheet, whatever it holds. */
const quoted = (text: string) => `"${text.replace(/[^\p{L}\p{N} .,()-]/gu, (c) => `\\${c.codePointAt(0)!.toString(16)} `)}"`;

/** Puts `text` at the bottom of every page while the page is printed: a loose sheet says what it belongs to. */
function useEveryPage(text: string) {
  useEffect(() => {
    let style: HTMLStyleElement | null = null;
    const off = () => {
      style?.remove();
      style = null;
    };
    const on = () => {
      off();
      style = document.createElement("style");
      style.textContent = `@page { @bottom-left { content: ${quoted(text)}; font: 9pt sans-serif; color: #5a6878; } }`;
      document.head.append(style);
    };
    window.addEventListener("beforeprint", on);
    window.addEventListener("afterprint", off);
    return () => {
      off();
      window.removeEventListener("beforeprint", on);
      window.removeEventListener("afterprint", off);
    };
  }, [text]);
}

/** A list of the parts, to find the same place on screen and on paper. */
function Contents({ names }: { names: string[] }) {
  const { t } = useCopy();
  const go = (e: MouseEvent, number: number) => {
    e.preventDefault();
    const part = document.getElementById(partId(number));
    part?.scrollIntoView?.({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
    part?.querySelector("h2")?.focus({ preventScroll: true });
  };
  return (
    <nav className="sv-contents" aria-label={t("report.contents")}>
      <ul>
        {names.map((name, i) => (
          <li key={name}>
            <a href={`#${partId(i + 1)}`} onClick={(e) => go(e, i + 1)}>
              {name}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** The report itself: the same on the draft, the prepared page, the shared page and paper. */
export default function ReportBody({ report, ready, logo, write, onOpen, children }: Props) {
  const { locale, t } = useCopy();
  const { refresh_failed: failed, prepared_at: prepared } = report;
  const several = report.sections.length > 1;
  const nameOf = (s: ReportSection, i: number) => (several ? `${i + 1}. ${s.title}` : s.title);
  const at = prepared ? moment(locale, prepared) : "";
  useEveryPage([`${report.company}. ${report.title}`, !saysPeriod(locale, report) && span(locale, report.period)].filter(Boolean).join(", "));
  return (
    <article className="sv-panel sv-report">
      <header>
        {logo === undefined ? <Logo /> : <LogoPicture src={logo} />}
        <p className="sv-company">{report.company}</p>
        <Heading name={report.title} tab={reportName(locale, report)} />
        {!saysPeriod(locale, report) && <p className="sv-period">{sentence(span(locale, report.period))}</p>}
        <p className="sv-small">
          {(!ready || !prepared
            ? [t("report.draft"), report.author && t("report.by", { who: report.author })]
            : [report.author ? t("report.prepared_by", { who: report.author, when: at }) : t("report.prepared", { when: at }), report.revised && t("report.revised", { number: report.revised.number })]
          )
            .filter(Boolean)
            .join(". ")}
        </p>
        <Samples names={report.samples} />
        {report.later && !(ready && prepared) && <p className="sv-small">{t("report.later", { months: monthsIn(locale, report.later) })}</p>}
        {report.not_loaded?.map((s) => (
          <p key={s.label} className="sv-line sv-note">
            <Mark tone="fail" />
            <span>
              {t(s.loaded_at ? "report.not_loaded" : "report.not_loaded_unknown", {
                source: s.label,
                when: moment(locale, s.at),
                loaded: s.loaded_at ? moment(locale, s.loaded_at) : "",
              })}{" "}
              <Link className="sv-textlink sv-noprint" href="/simple/sources">
                {t("report.to_sources")}
              </Link>
            </span>
          </p>
        ))}
        {failed && !report.not_loaded?.length && (
          <p className="sv-line sv-note">
            <Mark tone="fail" />
            <span>
              {failed.loaded_at
                ? t("report.refresh_failed", { when: moment(locale, failed.at), loaded: moment(locale, failed.loaded_at) })
                : t("report.refresh_failed_unknown", { when: moment(locale, failed.at) })}
            </span>
          </p>
        )}
        {report.newer_data && (
          <p className="sv-line sv-note">
            <Mark tone="warn" />
            <span>{t("report.newer")}</span>
          </p>
        )}
        {children}
      </header>
      {write ? (
        <Writing
          box={SUMMARY}
          label={t("report.summary")}
          text={report.summary}
          about={report.summary_text ?? {}}
          max={SUMMARY_MAX}
          write={write}
        />
      ) : (
        report.summary.trim() && <Words label={t("report.summary")} text={report.summary} />
      )}
      {report.sections.length >= CONTENTS_FROM && <Contents names={report.sections.map(nameOf)} />}
      {!report.sections.length && write && <p className="sv-section sv-noprint">{t("report.no_parts")}</p>}
      {runs(report.sections).map((run) => {
        const parts = run.map((i) => {
          const s = report.sections[i];
          return <Section key={s.slug} section={s} reported={report.period} number={several ? i + 1 : null} write={write} onOpen={onOpen} together={run.length > 1 && !mixed(run.map((j) => report.sections[j]))} />;
        });
        if (run.length < 2) return parts[0];
        return (
          <div key={report.sections[run[0]].slug} className={`sv-figures${write ? " sv-figures-draft" : ""}${report.sections[run[0]].new_page ? " sv-new-page" : ""}`}>
            {parts}
            {run.every((i) => !report.sections[i].dated) && <p className="sv-small sv-figures-all">{t("report.tiles_undated")}</p>}
          </div>
        );
      })}
      <ReportEnd report={report} ready={ready} nameOf={nameOf} />
    </article>
  );
}
