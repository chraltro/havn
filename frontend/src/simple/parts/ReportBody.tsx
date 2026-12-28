import { memo, useId, type ReactNode } from "react";
import TimeChart from "../../charts/TimeChart";
import { useCopy } from "../context";
import { dateText, difference, measured, moment, percent, period, sentence, span, when } from "../format";
import { ofOne } from "../chartLook";
import { columnLabel, type StringId } from "../strings";
import type { ReportContent, ReportPeriod, ReportSection, ReportWords } from "../types";
import Button from "./Button";
import ChecksList from "./ChecksList";
import ChecksSummary from "./ChecksSummary";
import DataTable from "./DataTable";
import Heading from "./Heading";
import Mark from "./Mark";
import Picture from "./Picture";

const CAPTION: Record<string, StringId> = {
  month: "report.chart_month",
  quarter: "report.chart_quarter",
  year: "report.chart_year",
};
export const SUMMARY_MAX = 10_000;
export const COMMENT_MAX = 5_000;

/** The box at the top. The others are called by their answer's slug. */
export const SUMMARY = "@summary";

export interface Writer {
  change: (box: string, text: string) => void;
  /** Present when the language model can be asked for a text for one box. */
  propose?: (box: string) => void;
  /** The language model is writing. */
  writing: boolean;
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
  return (
    <div className="sv-table-scroll">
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
          {section.changes!.map((c) => (
            <tr key={c.kind}>
              <th scope="row">{sentence(span(locale, c.period))}</th>
              <td className="sv-num">{measured(locale, c.value, section.unit)}</td>
              <td className="sv-num">
                {points ? t("report.points", { value: difference(locale, c.difference) }) : difference(locale, c.difference)}
              </td>
              {!points && <td className="sv-num">{c.percent === null ? "" : percent(locale, c.percent)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Problem({ section, reported }: { section: ReportSection; reported: ReportPeriod }) {
  const { locale, t } = useCopy();
  const id =
    section.problem === "coarser"
      ? (`report.coarser_${section.grain === "year" ? "year" : "quarter"}` as const)
      : (`report.${section.problem!}` as const);
  return <p className="sv-cap">{t(id, { period: span(locale, reported) })}</p>;
}

const Section = memo(function Section({ section, reported, write }: { section: ReportSection; reported: ReportPeriod; write?: Writer }) {
  const { locale, t } = useCopy();
  const { value = null, comment } = section;
  const name = columnLabel(locale, section.metric ?? "", section.label ?? undefined);
  const read = section.as_of ?? section.loaded_at ?? section.built_at;
  const asOf = section.kind === "as_of";
  const notes: string[] = [];
  if (section.data_until) notes.push(t("report.data_until", { period: period(locale, section.data_until, "month") }));
  if (section.loaded_early) notes.push(t("report.loaded_early"));
  if (section.by_week) notes.push(t("report.by_week"));
  if (section.limited) notes.push(t("report.limited"));

  return (
    <section className="sv-answer">
      <div className="sv-together">
        <h2>{section.title}</h2>
        {section.problem ? (
          <Problem section={section} reported={reported} />
        ) : value === null ? (
          <p className="sv-cap">{asOf ? t("table.empty") : t("report.no_figure", { period: span(locale, reported) })}</p>
        ) : (
          <p className="sv-figure">
            {measured(locale, value, section.unit)}
            {asOf ? (
              read && <small> {t("report.as_of", { when: dateText(locale, read) })}</small>
            ) : (
              <small> {t("figure.in", { period: span(locale, reported) })}</small>
            )}
          </p>
        )}
        {notes.map((n) => (
          <p key={n} className="sv-line sv-note">
            <Mark tone="warn" />
            <span>{n}</span>
          </p>
        ))}
        {!!section.changes?.length && <Changes section={section} />}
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
          <Picture picture={section.picture} look={section.look} name={name} marked={section.picture.split || !reported ? null : reported} height={200} />
        </div>
      )}
      {!section.problem && section.chart && !section.picture?.grain && (
        <div className="sv-chart">
          <TimeChart
            {...section.chart}
            unit={section.unit}
            marked={reported}
            name={name}
            config={ofOne(section.look, section.metric)}
            caption={t(CAPTION[section.chart.grain] ?? "report.chart_month", { name, period: sentence(span(locale, reported)) })}
            locale={locale}
            height={200}
          />
        </div>
      )}
      {/* The bars have their numbers written on them. */}
      {!section.problem && section.table && !(section.picture?.form === "bars" && section.picture.rows.length > 1) && (
        <div className="sv-short">
          <DataTable table={section.table} label={section.title} />
        </div>
      )}
      {(!section.problem || section.checks.length > 0) && (
        <div className="sv-together sv-checked">
          <h3>{t("report.checks")}</h3>
          {section.checks.length ? (
            <>
              {/* All of them on paper, where nothing can be opened. */}
              <div className="sv-noprint">
                <ChecksSummary checks={section.checks} />
              </div>
              <div className="sv-printonly">
                <ChecksList checks={section.checks} />
              </div>
              {section.checked_at && <p className="sv-small">{t("report.checks_whole", { when: moment(locale, section.checked_at) })}</p>}
            </>
          ) : (
            <p className="sv-line">
              <Mark tone="wait" />
              <span>{t("report.not_checked")}</span>
            </p>
          )}
          {section.loaded_at ? (
            <p className="sv-small">{t("report.loaded", { when: moment(locale, section.loaded_at) })}</p>
          ) : (
            section.built_at && <p className="sv-small">{t("report.built", { when: moment(locale, section.built_at) })}</p>
          )}
        </div>
      )}
    </section>
  );
});

/** What the report is called in a list of files. */
export function useReportName(report: Pick<ReportContent, "title" | "company" | "period">) {
  const { locale } = useCopy();
  return `${report.title}, ${span(locale, report.period)}, ${report.company}`;
}

interface Props {
  report: ReportContent & { summary_text?: ReportWords | null };
  /** Whether the figures are frozen. */
  ready: boolean;
  /** Present on a draft: the words can be changed. */
  write?: Writer;
  /** What the screen has to say about the report, under its title. */
  children?: ReactNode;
}

/** The report itself: the same on the draft, the prepared page, the shared page and paper. */
export default function ReportBody({ report, ready, write, children }: Props) {
  const { locale, t } = useCopy();
  const { refresh_failed: failed, prepared_at: prepared } = report;
  return (
    <article className="sv-panel sv-report">
      <header>
        <p className="sv-company">{report.company}</p>
        <Heading name={report.title} tab={useReportName(report)} />
        <p className="sv-period">{sentence(span(locale, report.period))}</p>
        <p className="sv-small">{ready && prepared ? t("report.prepared", { when: moment(locale, prepared) }) : t("report.draft")}</p>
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
      {report.sections.map((s) => (
        <Section key={s.slug} section={s} reported={report.period} write={write} />
      ))}
    </article>
  );
}
