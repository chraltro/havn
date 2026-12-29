import { memo, useEffect, useId, useMemo, useState, type MouseEvent, type ReactNode } from "react";
import { movedAt } from "../summary";
import { spanText } from "../../charts/format";
import TimeChart from "../../charts/TimeChart";
import { useCopy } from "../context";
import { between, cellUnit, dateText, dayBefore, difference, measured, moment, monthsIn, percent, period, sentence, span, when } from "../format";
import { reducedMotion } from "../motion";
import { ofOne } from "../chartLook";
import { columnLabel, type StringId } from "../strings";
import type { Locale, ReportContent, ReportPeriod, ReportSection, ReportWords } from "../types";
import { Caveat } from "./Basis";
import Button from "./Button";
import ChecksSummary from "./ChecksSummary";
import DataTable from "./DataTable";
import Heading from "./Heading";
import Logo, { LogoPicture } from "./Logo";
import Mark from "./Mark";
import Opening from "./Opening";
import Picture from "./Picture";
import Samples from "./Samples";
import ReportEnd from "./ReportEnd";
import ReportTune, { type Tune } from "./ReportTune";
import TableScroll from "./TableScroll";
import { TileBody } from "./Tile";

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

function Words({ label, text }: { label: string; text: string }) {
  return (
    <div className="sv-words">
      <p className="sv-small">{label}</p>
      <p className="sv-typed">{text.trim()}</p>
    </div>
  );
}

function Changes({ section }: { section: ReportSection }) {
  const { locale, t } = useCopy();
  const points = section.unit === "%";
  const rows = [
    ...(section.changes ?? []).map((c) => ({ ...c, name: sentence(span(locale, c.period)) })),
    ...(section.budget ? [{ ...section.budget, name: t("report.budget") }] : []),
  ];
  return (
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
              <td className="sv-num">{measured(locale, c.value, cellUnit(section.unit))}</td>
              <td className="sv-num">
                {points ? t("report.points", { value: difference(locale, between(section.value!, c.value)) }) : difference(locale, between(section.value!, c.value))}
              </td>
              {!points && (
                <td className="sv-num">{says(c) ? percent(locale, c.percent!) : <span className="sv-none">{t("report.no_percent")}</span>}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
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

/** More names than this are not printed under a chart that shows the largest of them. */
const ON_PAPER = 60;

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
}

const partId = (number: number) => `sv-part-${number}`;

/** The numbers of a part, line by line, with what is written beside each. `every`: somebody asked for all of them. */
function Lines({ section, write, every }: { section: ReportSection; write?: Writer; every: boolean }) {
  const { t } = useCopy();
  const { slug, table, notes, keys } = section;
  const beside = notes && {
    label: t("report.comment"),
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
          />
          <span className="sv-printonly">{notes[i]}</span>
        </>
      ) : (
        notes[i]
      ),
  };
  return (
    <DataTable still printed table={every ? { ...table!, ends: undefined, at: undefined } : table!} label={section.title} beside={beside} />
  );
}

const Section = memo(function Section({ section, reported, number, write }: PartProps) {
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
      ? read && (section.held ? spanText(locale, ...section.held) : t("report.as_of", { when: dateText(locale, read) }))
      : section.stands
        ? t("report.as_of", { when: dayBefore(locale, section.stands) })
        : t("figure.in", { period: span(locale, about) });
  const [every, setEvery] = useState(false);
  const against = useMemo(() => movedAt(locale, section.chart?.points ?? [], section.chart?.grain, section.unit), [locale, section]);
  const drawn = section.picture?.form === "bars" && section.picture.rows.length > 1;
  const listed = !drawn || section.show_table;
  const [lines, bars] = [section.table?.rows.length ?? 0, section.picture?.rows.length ?? 0];
  const beyond = lines > bars && lines <= ON_PAPER;
  const notes: string[] = [];
  if (section.data_until) notes.push(t("report.data_until", { period: period(locale, section.data_until, "month") }));
  if (section.loaded_early) notes.push(t("report.loaded_early"));
  if (section.by_week) notes.push(t("report.by_week"));
  if (section.limited) notes.push(t("report.limited"));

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
            {!section.dated && <p className="sv-small">{t("report.tile_undated")}</p>}
            <TileBody tile={section.tile} />
          </>
        ) : value === null ? (
          <p className="sv-cap">{asOf ? t("table.empty") : t("report.no_figure", { period: span(locale, about) })}</p>
        ) : section.opening ? (
          <Opening of={section.opening} label={section.title} page />
        ) : (
          <p className={first ? "sv-figure sv-named" : "sv-figure"}>
            {first ? first.label : measured(locale, value, section.unit)}
            {first ? (
              <small> {[[section.called, measured(locale, first.value, section.unit)].filter(Boolean).join(" "), when, section.among].filter(Boolean).join(", ")}</small>
            ) : (
              <>
                {section.called && <small> {section.called}</small>}
                {when && <small> {when}</small>}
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
        {(!!section.changes?.length || section.budget) && <Changes section={section} />}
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
      {!section.problem && section.picture && (section.picture.grain || section.picture.rows.length > 1) && (
        <div className="sv-chart">
          <Picture picture={section.picture} look={section.look} name={name} marked={section.picture.grain && !section.picture.split ? about : null} caption={section.picture.grain && !section.picture.split ? t(CAPTION[section.picture.grain] ?? "report.chart_month", { name, period: sentence(span(locale, about)) }) : undefined} height={176} total={section.table?.columns.some((c) => c.adds && c.name === section.metric) ? section.value : null} />
        </div>
      )}
      {!section.problem && section.chart && !section.picture?.grain && (
        <div className="sv-chart">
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
          <div className={listed || every ? "sv-short" : "sv-printonly"}>
            <Lines section={section} write={write} every={!listed && every} />
          </div>
        </>
      )}
      {(!section.problem || section.checks.length > 0) && !section.checks_off && (
        <div className="sv-together sv-checked">
          {section.checks.length ? (
            <ChecksSummary checks={section.checks} limits />
          ) : (
            <p className="sv-line">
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
export default function ReportBody({ report, ready, logo, write, children }: Props) {
  const { locale, t } = useCopy();
  const { refresh_failed: failed, prepared_at: prepared } = report;
  const several = report.sections.length > 1;
  const nameOf = (s: ReportSection, i: number) => (several ? `${i + 1}. ${s.title}` : s.title);
  const at = prepared ? moment(locale, prepared) : "";
  useEveryPage(`${report.company}. ${report.title}, ${span(locale, report.period)}`);
  return (
    <article className="sv-panel sv-report">
      <header>
        {logo === undefined ? <Logo /> : <LogoPicture src={logo} />}
        <p className="sv-company">{report.company}</p>
        <Heading name={report.title} tab={reportName(locale, report)} />
        {!saysPeriod(locale, report) && <p className="sv-period">{sentence(span(locale, report.period))}</p>}
        <p className="sv-small">{!ready || !prepared ? t("report.draft") : report.author ? t("report.prepared_by", { who: report.author, when: at }) : t("report.prepared", { when: at })}</p>
        <Samples names={report.samples} />
        {report.later && <p className="sv-small">{t("report.later", { months: monthsIn(locale, report.later) })}</p>}
        {failed && (
          <p className="sv-line sv-note">
            <Mark tone="fail" />
            <span>
              {failed.loaded_at
                ? t("report.refresh_failed", { when: moment(locale, failed.at), loaded: moment(locale, failed.loaded_at) })
                : t("report.refresh_failed_unknown", { when: moment(locale, failed.at) })}
            </span>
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
      {ready && report.sections.length >= CONTENTS_FROM && <Contents names={report.sections.map(nameOf)} />}
      {report.sections.map((s, i) => (
        <Section key={s.slug} section={s} reported={report.period} number={several ? i + 1 : null} write={write} />
      ))}
      <ReportEnd report={report} ready={ready} nameOf={nameOf} />
    </article>
  );
}
