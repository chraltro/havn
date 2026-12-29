import { useEffect, useState } from "react";
import { dashboardPath } from "../../navigation";
import { useCopy, useEngineerLink } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  forgetPeriod,
  itsOwnPeriods,
  dashboardKey,
  dashboards,
  lastFront,
  listKey,
  readAhead,
  rememberFront,
  type Dashboard,
  type DashboardList,
} from "../dashboards";
import { covered, measuredAs, over, when } from "../format";
import { useLoad } from "../pages/useLoad";
import { useStaleChecks } from "../pages/useStaleChecks";
import { useProgress } from "../pages/useProgress";
import { checksLine, largest, trustLine, afterFigure } from "../summary";
import { hasBackground, themed } from "../themes";
import type { AnswerCard, Headline, Locale } from "../types";
import Link from "./Link";
import Mark from "./Mark";
import OneName from "./OneName";
import PageChecked from "./PageChecked";
import Samples from "./Samples";
import PeriodPicker, { OwnChoice } from "./PeriodPicker";
import { useAllChecked } from "./Tile";
import BoardPages from "./BoardPages";

/** How many saved answers stand under the dashboard. A list with one or two more is shown whole. */
const SAVED = 5;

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

/** Whether an answer passed every check, with nothing left to say about it. */
const passed = (locale: Locale, answer: AnswerCard, checking: boolean) => {
  const line = checksLine(locale, answer.checks, answer.status, checking);
  return line.tone === "pass" && !line.partly;
};

/** What there is to say about an answer's checks. Nothing where all passed: the page says that once for all of them. */
function CheckLine({ answer, checking }: { answer: AnswerCard; checking: boolean }) {
  const { locale } = useCopy();
  if (passed(locale, answer, checking)) return null;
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
  const { locale } = useCopy();
  const first = h.opening?.rows[0];
  if (first)
    return (
      <span className="sv-num">
        {first.text} <span className="sv-small">{first.label}</span>
      </span>
    );
  const shown = h.value === null ? null : largest(locale, h, measuredAs(locale, h.look?.amounts, h.unit));
  if (!shown) return null;
  const said = afterFigure(locale, h, shown, true);
  return (
    <span className="sv-num">
      {shown.text}
      {said && <span className="sv-small"> {said}</span>}
    </span>
  );
}

interface Props {
  dashboard: Dashboard;
  answers: AnswerCard[];
  /** The answers' numbers are still to come. */
  pending?: boolean;
  /** The answers that are being checked right now. */
  checking: string[];
  reload: () => Promise<void>;
}

export default function FrontDashboard({ dashboard, answers, pending, checking, reload }: Props) {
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
  const itsOwn = itsOwnPeriods(dashboard, chosenPeriod(id));
  const href = `/simple/d/${encodeURIComponent(dashboard.id)}`;
  const [allSaved, setAllSaved] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  // The same choice as on the dashboard's own page.
  const pick = async (next: string | null) => {
    if (next === null || (next === dashboard.usual_period && !dashboard.own_periods)) forgetPeriod(dashboard.id);
    else choosePeriod(dashboard.id, next);
    setChosen(next ?? dashboard.usual_period ?? null);
    await reload();
    setChosen(null);
  };
  const others = answers.filter((a) => !dashboard.tiles.some((x) => x.answer === a.slug));
  // One with something to say about its checks is never among those left out.
  const listed = allSaved || others.length <= SAVED + 2 ? others : others.filter((a, i) => i < SAVED || (a.preview && !passed(locale, a, checking.includes(a.slug))));
  // Said once for the figures where every check passed; one with more to say says it itself.
  const allChecked = useAllChecked();
  const checked =
    !pending &&
    allChecked(dashboard.tiles, {
      fine: others.filter((a) => a.preview && passed(locale, a, checking.includes(a.slug))).map((a) => a.updated_at),
      figures: others.filter((a) => a.preview).length,
    });
  const edit = engineer && dashboard.can.change;
  return (
    <div className="sv-front">
      <div className="sv-dash-head">
        <div className="sv-front-top">
          <h2 className="sv-front-title">
            <Link href={href}>{dashboard.title}</Link>
          </h2>
        </div>
        <PeriodPicker period={dashboard.period} chosen={chosen ?? dashboard.period.id} own={itsOwn} onPick={pick} />
        {!itsOwn && <OwnChoice period={dashboard.period} usual={dashboard.usual_period} mine={dashboard.own_periods && !!chosenPeriod(dashboard.id)} onPick={pick} onBack={() => pick(null)} />}
        {edit && (
          <Link className="sv-textlink sv-front-edit" href={dashboardPath(dashboard.id, { edit: true })}>
            {t("dash.engineer")}
          </Link>
        )}
        {!!dashboard.said?.length && <p className="sv-small">{dashboard.said.join(" · ")}</p>}
      </div>
      <div aria-busy={!!chosen} data-waiting={chosen ? "" : undefined} className={hasBackground(dashboard.theme) ? "sv-themed" : undefined} style={themed(dashboard.theme)}>
        <BoardPages board={dashboard} links plain />
        <PageChecked tiles={dashboard.tiles} signed={dashboard.signed} />
        <OneName names={dashboard.names} />
      </div>
      {others.length > 0 && (
        <section className="sv-section">
          <h2>{t("home.others")}</h2>
          <ul className="sv-rows sv-others">
            {listed.map((a) => (
              <li key={a.slug}>
                <Link href={`/simple/a/${encodeURIComponent(a.slug)}`}>{over(a.title, a.time)}</Link>
                {a.headline && <SmallFigure headline={a.headline} />}
                {a.preview && <CheckLine answer={a} checking={checking.includes(a.slug)} />}
              </li>
            ))}
          </ul>
          {(allSaved || listed.length < others.length) && (
            <button type="button" className="sv-textlink sv-small" aria-expanded={allSaved} onClick={() => setAllSaved(!allSaved)}>
              {allSaved ? t("home.open_fewer") : t("home.open_more", { count: others.length - listed.length })}
            </button>
          )}
        </section>
      )}
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      <Samples names={dashboard.samples} />
    </div>
  );
}
