import { useCopy } from "../context";
import { when } from "../format";
import { checksLine, headlineSentence, trustLine } from "../summary";
import type { AnswerCard } from "../types";
import { Caveat } from "./Basis";
import Link from "./Link";
import Mark from "./Mark";
import { Figure } from "./ResultView";

/** A saved answer on the front page: the number, one sentence, and whether it is checked. */
export default function AnswerTile({ answer, checking }: { answer: AnswerCard; checking: boolean }) {
  const { locale, t } = useCopy();
  const { headline, preview } = answer;
  const line = checksLine(locale, answer.checks, answer.status, checking);
  return (
    <li>
      <Link className="sv-tile sv-tile-open" href={`/simple/a/${encodeURIComponent(answer.slug)}`}>
        <h2>{answer.title}</h2>
        {headline && headline.value !== null ? (
          <>
            <Figure headline={headline} />
            <p className="sv-cap">{headlineSentence(locale, headline, preview?.columns ?? [])}</p>
          </>
        ) : (
          <p className="sv-cap">{t(headline?.impossible ? "figure.impossible" : preview ? "home.no_figure" : "home.unreadable")}</p>
        )}
        <Caveat text={answer.caveat} />
        {preview && (
          <p className="sv-line sv-tile-foot">
            {line.tone !== "pass" && <Mark tone={line.tone} />}
            <span>{trustLine(locale, line, answer.updated_at && when(locale, answer.updated_at))}</span>
          </p>
        )}
      </Link>
    </li>
  );
}
