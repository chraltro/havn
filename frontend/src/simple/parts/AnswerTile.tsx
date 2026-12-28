import Waiting from "../../Waiting";
import TimeChart from "../../charts/TimeChart";
import { useCopy } from "../context";
import { when } from "../format";
import { ofOne } from "../chartLook";
import { columnLabel } from "../strings";
import { checksLine, headlineSentence, trustLine } from "../summary";
import type { AnswerCard } from "../types";
import Link from "./Link";
import Mark from "./Mark";
import Picture from "./Picture";
import { openTile } from "./openTile";
import { Figure } from "./ResultView";
import TileCaveat from "./TileCaveat";
import ToAnswer from "./ToAnswer";

/** Room for a year, and for the month the figure is about when that is further back. */
const POINTS = 13;

function SmallChart({ answer }: { answer: AnswerCard }) {
  const { locale } = useCopy();
  const { headline, chart } = answer;
  if (!headline || headline.impossible) return null;
  if (headline.picture) {
    const { picture } = headline;
    if (!picture.rows.length) return null;
    return <Picture picture={picture} look={headline.look} name={answer.title} height={130} fill={picture.form !== "bars"} />;
  }
  if (headline.periods.length > 1) {
    // Newest first, as the server sends them.
    const own = headline.periods.findIndex((p) => p[0] === headline.period);
    const points = headline.periods.slice(0, Math.max(POINTS, own + 2)).reverse();
    if (points.every((p) => p[1] === null)) return null;
    const at = points.findIndex((p) => p[0] === headline.period);
    return (
      <TimeChart
        points={points}
        form={chart?.type === "line" ? "line" : "columns"}
        grain={headline.grain}
        unit={headline.unit}
        marked={at < 0 ? null : { start: points[at][0].slice(0, 10), end: points[at + 1]?.[0].slice(0, 10) ?? "9999-12-31" }}
        name={columnLabel(locale, headline.metric).toLowerCase()}
        config={ofOne(headline.look, headline.metric)}
        locale={locale}
        height={130}
        fill
      />
    );
  }
  return null;
}

/** A saved answer on the front page: the number, one sentence, its chart in small, and whether it is checked. */
export default function AnswerTile({ answer, pending, checking }: { answer: AnswerCard; pending?: boolean; checking: boolean }) {
  const { locale, t } = useCopy();
  const { headline, preview } = answer;
  const line = checksLine(locale, answer.checks, answer.status, checking);
  const href = `/simple/a/${encodeURIComponent(answer.slug)}`;
  return (
    <li>
      <article className="sv-tile sv-tile-open" onClick={openTile(href)}>
        <h2>
          <Link href={href}>{answer.title}</Link>
        </h2>
        {pending ? (
          <Waiting label={t("state.loading")} />
        ) : headline && headline.value !== null ? (
          <>
            <Figure headline={headline} />
            <p className="sv-cap">{headlineSentence(locale, headline, preview?.columns ?? [], true)}</p>
          </>
        ) : (
          <p className="sv-cap">{headline?.period && !headline.impossible ? headlineSentence(locale, headline, []) : t(headline?.impossible ? "figure.impossible" : preview ? "home.no_figure" : "home.unreadable")}</p>
        )}
        <TileCaveat text={answer.caveat} href={href} />
        <ToAnswer href={href}>
          <SmallChart answer={answer} />
        </ToAnswer>
        {headline?.covers && <p className="sv-tile-note">{headline.covers}</p>}
        {preview && (
          <p className="sv-line sv-tile-foot">
            {line.tone !== "pass" && <Mark tone={line.tone} />}
            <span>{trustLine(locale, line, answer.updated_at && when(locale, answer.updated_at))}</span>
          </p>
        )}
      </article>
    </li>
  );
}
