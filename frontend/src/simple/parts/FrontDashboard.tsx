import { useEffect, useState } from "react";
import { dashboardPath } from "../../navigation";
import { useCopy, useEngineerLink } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  dashboardKey,
  dashboards,
  lastFront,
  listKey,
  readAhead,
  rememberFront,
  type Dashboard,
  type DashboardList,
} from "../dashboards";
import { covered, measured, when } from "../format";
import { useLoad } from "../pages/useLoad";
import { useStaleChecks } from "../pages/useStaleChecks";
import { useProgress } from "../pages/useProgress";
import { checksLine, figureOf, trustLine } from "../summary";
import type { AnswerCard, Headline } from "../types";
import Link from "./Link";
import Mark from "./Mark";
import PeriodPicker from "./PeriodPicker";
import TileGrid from "./TileGrid";

type Front = { dashboard: Dashboard | null; build: boolean };

/** The dashboard for the front page: null while it is looked up, `dashboard: null` when there is none. */
export function useFront(): { front: Front | null; reload: () => Promise<void> } {
  const { locale } = useCopy();
  const list = useLoad<DashboardList>(() => dashboards.list(locale), [locale], () => listKey(locale));
  // Until the list has said which one it is, the one shown last time is asked for.
  const id = list.data ? list.data.front : list.failure ? null : lastFront();
  const listed = list.data?.front;
  useEffect(() => {
    if (listed !== undefined) rememberFront(listed);
  }, [listed]);
  const shown = useLoad<Dashboard | null>(
    async () => (id ? dashboards.get(id, chosenPeriod(id), locale) : null),
    [id, locale],
    () => (id ? dashboardKey(id, chosenPeriod(id), locale) : null),
  );
  // Another period or a finished job changes the dashboard, never which one is in front.
  const reload = shown.reload;
  // The front page has its answers either way.
  if (list.failure) return { front: { dashboard: null, build: false }, reload };
  if (!list.data) return { front: null, reload };
  const settled = !id || (shown.data?.id === id) || !!shown.failure;
  return { front: settled ? { dashboard: id && shown.data?.id === id ? shown.data : null, build: !!list.data.can?.build } : null, reload };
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

/** An answer's number in a line of its own, with what it is of. */
function SmallFigure({ headline: h }: { headline: Headline }) {
  const { locale, t } = useCopy();
  const shown = h.value === null ? null : figureOf(locale, h.value, h.of);
  if (!shown) return null;
  const said = [shown.said, h.period && t("figure.in", { period: covered(locale, h.period, h.grain, h.span) })].filter(Boolean).join(" ");
  return (
    <span className="sv-num">
      {measured(locale, shown.value, h.unit)}
      {said && <span className="sv-small"> {said}</span>}
    </span>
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
  const engineer = useEngineerLink();
  useStaleChecks(dashboard.tiles, reload);
  useProgress(dashboard.refresh.running, () => dashboards.progress(dashboard.id), reload);
  const { id, period, refresh } = dashboard;
  useEffect(() => {
    if (refresh.running) return;
    return readAhead(dashboard, locale);
    // The period on the screen is what there is to read ahead from.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, period.id, refresh.running, locale]);
  const href = `/simple/d/${encodeURIComponent(dashboard.id)}`;
  const [chosen, setChosen] = useState<string | null>(null);
  // The same choice as on the dashboard's own page.
  const pick = async (next: string) => {
    choosePeriod(dashboard.id, next);
    setChosen(next);
    await reload();
    setChosen(null);
  };
  const others = answers.filter((a) => !dashboard.tiles.some((x) => x.answer === a.slug));
  return (
    <div className="sv-front">
      <div className="sv-dash-head">
        <div className="sv-front-top">
          <h2 className="sv-front-title">
            <Link href={href}>{dashboard.title}</Link>
          </h2>
          {engineer && dashboard.can.change && (
            <Link className="sv-textlink sv-small" href={dashboardPath(dashboard.id, { edit: true })}>
              {t("dash.engineer")}
            </Link>
          )}
        </div>
        <PeriodPicker period={dashboard.period} chosen={chosen ?? dashboard.period.id} onPick={pick} />
      </div>
      <div aria-busy={!!chosen} data-waiting={chosen ? "" : undefined}>
        <TileGrid tiles={dashboard.tiles} links plain />
      </div>
      {others.length > 0 && (
        <section className="sv-section">
          <h2>{t("home.others")}</h2>
          <ul className="sv-rows sv-others">
            {others.map((a) => (
              <li key={a.slug}>
                <Link href={`/simple/a/${encodeURIComponent(a.slug)}`}>{a.title}</Link>
                {a.headline && <SmallFigure headline={a.headline} />}
                {a.preview && <CheckLine answer={a} checking={checking.includes(a.slug)} />}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
