import type { ReactNode } from "react";
import { textOf } from "../../charts/columns";
import { measureOf } from "../../charts/measure";
import Waiting from "../../Waiting";
import TimeChart from "../../charts/TimeChart";
import { CountedIn } from "../../charts/Tooltip";
import { Months, NameRows } from "../boards/Bars";
import { CLOSED, FieldContext, useField } from "../boards/context";
import { drawsMonths, namesIn } from "../boards/draws";
import { useGrown } from "../boards/useGrown";
import { useCopy } from "../context";
import { measuredAs, over, when, wordOf } from "../format";
import { ofOne, overTime } from "../chartLook";
import { columnLabel } from "../strings";
import { openedWith, chartHolds, checksLine, headlineSentence, trustLine } from "../summary";
import type { AnswerCard } from "../types";
import Disclosure from "./Disclosure";
import Link from "./Link";
import Mark from "./Mark";
import Picture, { totalOfAll } from "./Picture";
import { openTile } from "./openTile";
import Opening from "./Opening";
import { Figure } from "./ResultView";
import { Caveat } from "./Basis";
import ToAnswer from "./ToAnswer";
import Told from "./Told";

/** Room for a year, and for the month the figure is about when that is further back. */
const POINTS = 13;

/** The chart of a saved answer in small; nothing for one without. */
export function SmallChart({ answer, height = 130 }: { answer: AnswerCard; height?: number }) {
  const { locale } = useCopy();
  const field = useField();
  const { headline, chart } = answer;
  const measure = headline ? measureOf({ label: columnLabel(locale, headline.metric, headline.label ?? undefined), unit: headline.unit, title: answer.title, unitSaid: !headline.opening }) : undefined;
  if (!headline || headline.impossible) return null;
  if (headline.picture) {
    const { picture } = headline;
    if (!picture.rows.length) return null;
    const names = field && namesIn(picture, headline.look);
    if (names) return <NameRows rows={names} unit={headline.unit} amounts={headline.look?.amounts} name={answer.title} rest={picture.rest} />;
    return <Picture picture={picture} look={headline.look} name={answer.title} measure={measure} height={height} fill={picture.form !== "bars"} total={headline.lead ? null : totalOfAll(headline.of, headline.value)} />;
  }
  if (headline.periods.length > 1) {
    // Newest first, as the server sends them.
    const own = headline.periods.findIndex((p) => p[0] === headline.period);
    const points = headline.periods.slice(0, Math.max(POINTS, own + 2)).reverse();
    if (points.every((p) => p[1] === null)) return null;
    const at = points.findIndex((p) => p[0] === headline.period);
    const marked = at < 0 ? null : { start: points[at][0].slice(0, 10), end: points[at + 1]?.[0].slice(0, 10) ?? "9999-12-31" };
    if (field && drawsMonths({ form: overTime(chart) === "line" ? "line" : "column", grain: headline.grain, points, look: headline.look }))
      return <Months points={points} grain={headline.grain} unit={headline.unit} marked={marked} name={answer.title} say={measuredAs(locale, headline.look?.amounts, headline.unit)} />;
    return (
      <CountedIn.Provider value={wordOf(columnLabel(locale, headline.metric, headline.label ?? undefined), headline.unit, headline.type)}>
        <TimeChart
          points={points}
          form={overTime(chart)}
          grain={headline.grain}
          unit={headline.unit}
          marked={marked}
          name={columnLabel(locale, headline.metric, headline.label ?? undefined).toLowerCase()}
          config={ofOne(headline.look, headline.metric)}
          measure={measure}
          locale={locale}
          height={height}
          fill
        />
      </CountedIn.Provider>
    );
  }
  return null;
}

/** Whether an answer is a list of names with a number each, and shown as that. */
const isList = ({ chart, headline, preview }: AnswerCard) =>
  chart?.type === "table" && !!headline && !headline.grain && !!preview?.rows.length && preview.columns[1] === headline.metric;

/** The number the names are ordered by, which is the one the question is about, else the first. */
const listedBy = ({ headline, preview }: AnswerCard) => Math.max(1, preview!.columns.indexOf(headline!.top?.metric ?? ""));

/** The names and their numbers, for an answer that is shown as a table. */
function SmallList({ answer }: { answer: AnswerCard }) {
  const { locale, t } = useCopy();
  const { headline, preview, title } = answer;
  const at = listedBy(answer);
  return (
    <table className="sv-table sv-small-list" aria-label={title}>
      <tbody>
        {preview!.rows.map(({ 0: name, [at]: value }, i) => (
          <tr key={i}>
            <td>{name === null ? t("value.none") : (preview!.names?.[String(name)] ?? textOf(name, locale))}</td>
            <td className="sv-num">{typeof value === "number" ? measuredAs(locale, headline!.look?.amounts, headline!.unit)(value) : t("value.none")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AnswerBody({ answer, pending, checking }: { answer: AnswerCard; pending?: boolean; checking: boolean }) {
  const { locale, t } = useCopy();
  const field = useField();
  const { headline, preview } = answer;
  const opening = openedWith(locale, headline);
  const line = checksLine(locale, answer.checks, answer.status, checking);
  const href = `/simple/a/${encodeURIComponent(answer.slug)}`;
  return (
    <>
      {pending ? (
        <Waiting label={t("state.loading")} />
      ) : opening ? (
        <Opening of={opening} label={answer.title} />
      ) : headline && headline.value !== null ? (
        <>
          {field?.picked ? (
            <p className="sv-figure">
              {field.picked.text} <small>{field.picked.when}</small>
            </p>
          ) : (
            <Figure headline={headline} live />
          )}
          <p className="sv-cap">{headlineSentence(locale, headline, preview?.columns ?? [], true)}</p>
          {headline.left && <p className="sv-cap">{headline.left}</p>}
          <Told of={headline.told} className="sv-cap" said />
        </>
      ) : (
        <p className="sv-cap">{headline?.yours && !preview?.rows.length ? headline.yours : headline?.period && !headline.impossible ? headlineSentence(locale, headline, []) : headline?.covers && headline.value === null && !headline.few && !headline.impossible ? headline.covers : t(headline?.few ? "tile.few" : headline?.impossible ? "figure.impossible" : preview ? "home.no_figure" : "home.unreadable")}</p>
      )}
      {headline?.yours && !!preview?.rows.length && <p className="sv-small">{headline.yours}</p>}
      <Caveat text={answer.caveat} short />
      {!opening && (
        <ToAnswer href={href}>
          {isList(answer) ? (
            <SmallList answer={answer} />
          ) : headline?.than_usual ? (
            // The day is said in words, and the other days are there for whoever wants them.
            <Disclosure label={t("tile.days")}>
              <SmallChart answer={answer} />
            </Disclosure>
          ) : (
            <SmallChart answer={answer} />
          )}
        </ToAnswer>
      )}
      {headline?.comparison?.spans && chartHolds(locale, headline) && <p className="sv-tile-note">{chartHolds(locale, headline)}</p>}
      {headline?.covers && <p className="sv-tile-note">{headline.covers}</p>}
      {preview && (
        <p className="sv-line sv-tile-foot">
          {line.tone !== "pass" && <Mark tone={line.tone} />}
          <span>{trustLine(locale, line, answer.updated_at && when(locale, answer.updated_at))}</span>
        </p>
      )}
    </>
  );
}

/** A saved answer on the front page: the number, one sentence, its chart in small, and whether it is checked. */
export default function AnswerTile({ answer, pending, checking, tools, tone }: { answer: AnswerCard; pending?: boolean; checking: boolean; tools?: ReactNode; tone?: string }) {
  const { headline } = answer;
  const href = `/simple/a/${encodeURIComponent(answer.slug)}`;
  const name = over(answer.title, answer.time);
  const { press, grown } = useGrown(tone !== undefined && !pending && !!headline && !headline.impossible);
  const inside = <AnswerBody answer={answer} pending={pending} checking={checking} />;
  return (
    <li data-tile={answer.slug}>
      {tools}
      <FieldContext.Provider value={tone === undefined ? null : CLOSED}>
        <article className={`sv-tile sv-tile-open${tone ? ` ${tone}` : ""}`} onClickCapture={press} onClick={openTile(href)}>
          <h2>
            <Link href={href}>{name}</Link>
          </h2>
          {inside}
        </article>
      </FieldContext.Provider>
      {grown({ title: name, href, children: inside })}
    </li>
  );
}
