import { useEffect, useState } from "react";
import { useCopy } from "../context";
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
import { useLoad } from "../pages/useLoad";
import { useStaleChecks } from "../pages/useStaleChecks";
import { useProgress } from "../pages/useProgress";
import { seen } from "../seen";
import { hasBackground, themed } from "../themes";
import Link from "./Link";
import OneName from "./OneName";
import PageChecked from "./PageChecked";
import Samples from "./Samples";
import PeriodPicker from "./PeriodPicker";
import { useAllChecked } from "./Tile";
import BoardPages from "./BoardPages";

type Front = { dashboard: Dashboard | null; build: boolean };

/** The dashboard for the front page: null while it is looked up, `dashboard: null` when there is none. */
/** The dashboard on the front page. `awaited`: there was one here last time, and it is on its way. */
export function useFront(): { front: Front | null; awaited?: boolean; reload: () => Promise<void> } {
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
  if (!list.data) return { front: null, awaited: !!id, reload };
  const settled = !id || (shown.data?.id === id) || !!shown.failure;
  return { front: settled ? { dashboard: id && shown.data?.id === id ? shown.data : null, build: !!list.data.can?.build } : null, awaited: !settled, reload };
}

interface Props {
  dashboard: Dashboard;
  reload: () => Promise<void>;
}

export default function FrontDashboard({ dashboard, reload }: Props) {
  const { locale, t } = useCopy();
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
  // Offered to whoever has chosen another, unless the figures are known to follow the page's period anyway.
  const unchosen = seen.get<Dashboard>(dashboardKey(id, null, locale));
  const mayReturn = !!dashboard.own_periods && !!chosenPeriod(id) && (!unchosen || itsOwnPeriods(unchosen, null));
  const href = `/simple/d/${encodeURIComponent(dashboard.id)}`;
  const [chosen, setChosen] = useState<string | null>(null);
  // The same choice as on the dashboard's own page.
  const pick = async (next: string | null) => {
    if (next === null || (next === dashboard.usual_period && !dashboard.own_periods)) forgetPeriod(dashboard.id);
    else choosePeriod(dashboard.id, next);
    setChosen(next ?? dashboard.usual_period ?? null);
    await reload();
    setChosen(null);
  };
  const checked = useAllChecked()(dashboard.tiles);
  return (
    <div className="sv-front">
      <div className="sv-dash-head">
        <div className="sv-front-top">
          <h2 className="sv-front-title">
            <Link href={href}>{dashboard.title}</Link>
          </h2>
        </div>
        <PeriodPicker period={dashboard.period} chosen={chosen ?? dashboard.period.id} own={itsOwn} onPick={pick} quiet onOwn={mayReturn ? () => pick(null) : undefined} />
        {!!dashboard.said?.length && <p className="sv-small">{dashboard.said.join(" · ")}</p>}
      </div>
      <div aria-busy={!!chosen} data-waiting={chosen ? "" : undefined} className={hasBackground(dashboard.theme) ? "sv-themed" : undefined} style={themed(dashboard.theme)}>
        <BoardPages board={dashboard} links plain />
        <PageChecked tiles={dashboard.tiles} signed={dashboard.signed} />
        <OneName names={dashboard.names} />
      </div>
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      <Samples names={dashboard.samples} />
    </div>
  );
}
