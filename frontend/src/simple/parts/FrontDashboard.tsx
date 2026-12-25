import { useEffect } from "react";
import { useCopy } from "../context";
import { chosenPeriod, dashboards, PERIODS, type Dashboard } from "../dashboards";
import { measured, period, when } from "../format";
import { useLoad } from "../pages/useLoad";
import { useStaleChecks } from "../pages/useStaleChecks";
import { checksLine, trustLine } from "../summary";
import type { AnswerCard } from "../types";
import Link from "./Link";
import Mark from "./Mark";
import TileGrid from "./TileGrid";

type Front = { dashboard: Dashboard | null; build: boolean };

/** The dashboard for the front page: null while it is looked up, `dashboard: null` when there is none. */
export function useFront(): { front: Front | null; reload: () => Promise<void> } {
  const { locale } = useCopy();
  const { data, failure, reload } = useLoad<Front>(async () => {
    const list = await dashboards.list(locale);
    const id = list.front;
    return { dashboard: id ? await dashboards.get(id, chosenPeriod(id), locale) : null, build: list.can.build };
  }, [locale]);
  // The front page has its answers either way.
  return { front: data ?? (failure ? { dashboard: null, build: false } : null), reload };
}

function CheckLine({ answer, checking }: { answer: AnswerCard; checking: boolean }) {
  const { locale } = useCopy();
  const line = checksLine(locale, answer.checks, answer.status, checking);
  return (
    <p className="sv-line sv-small">
      {line.tone !== "pass" && <Mark tone={line.tone} />}
      <span>{trustLine(locale, line, answer.updated_at && when(locale, answer.updated_at))}</span>
    </p>
  );
}

interface Props {
  dashboard: Dashboard;
  answers: AnswerCard[];
  /** The answers that are being checked right now. */
  checking: string[];
  reload: () => Promise<void>;
}

export default function FrontDashboard({ dashboard, answers, checking, reload }: Props) {
  const { locale, t } = useCopy();
  useStaleChecks(dashboard.tiles, reload);
  const updating = dashboard.tiles.some((x) => x.trust?.refresh.running);
  useEffect(() => {
    if (!updating) return;
    const timer = setInterval(reload, 5000);
    return () => clearInterval(timer);
  }, [updating, reload]);
  const href = `/simple/d/${encodeURIComponent(dashboard.id)}`;
  const id = dashboard.period.id;
  const shown = (PERIODS as readonly string[]).includes(id) ? t(`period.${id as (typeof PERIODS)[number]}`) : period(locale, `${id}-01`, "month");
  const others = answers.filter((a) => !dashboard.tiles.some((x) => x.answer === a.slug));
  return (
    <div className="sv-front">
      <div className="sv-dash-head">
        <h2 className="sv-front-title">
          <Link href={href}>{dashboard.title}</Link>
        </h2>
        <span className="sv-small">{shown}</span>
      </div>
      <TileGrid tiles={dashboard.tiles} links plain />
      {others.length > 0 && (
        <section className="sv-section">
          <h2>{t("home.others")}</h2>
          <ul className="sv-rows sv-others">
            {others.map((a) => (
              <li key={a.slug}>
                <Link href={`/simple/a/${encodeURIComponent(a.slug)}`}>{a.title}</Link>
                {a.headline && a.headline.value !== null && (
                  <span className="sv-num">
                    {measured(locale, a.headline.value, a.headline.unit)}
                    {a.headline.period && (
                      <span className="sv-small"> {t("figure.in", { period: period(locale, a.headline.period, a.headline.grain) })}</span>
                    )}
                  </span>
                )}
                {a.preview && <CheckLine answer={a} checking={checking.includes(a.slug)} />}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
