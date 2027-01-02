import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  forgetPeriod,
  itsOwnPeriods,
  dashboardKey,
  dashboards,
  dropOthers,
  lastFront,
  listKey,
  movedTo,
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
import { tileName, type Holding } from "./TileGrid";

type Front = { dashboard: Dashboard | null; build: boolean };

/**
 * The dashboard on the front page: null while it is looked up, `dashboard: null` when there is none.
 * `awaited`: there was one here last time, and it is on its way. `elsewhere`: something else draws it.
 */
export function useFront(elsewhere = false): { front: Front | null; awaited?: boolean; reload: () => Promise<void>; choose: () => Promise<void> } {
  const { locale } = useCopy();
  const list = useLoad<DashboardList | null>(async () => (elsewhere ? null : dashboards.list(locale)), [locale, elsewhere], () => (elsewhere ? null : listKey(locale)));
  // Until the list has said which one it is, the one shown last time is asked for.
  const id = elsewhere ? null : list.data ? list.data.front : list.failure ? null : lastFront();
  const listed = list.data?.front;
  useEffect(() => {
    if (listed !== undefined && !elsewhere) rememberFront(listed);
  }, [listed, elsewhere]);
  const shown = useLoad<Dashboard | null>(
    async () => (id ? dashboards.get(id, chosenPeriod(id), locale) : null),
    [id, locale],
    () => (id ? dashboardKey(id, chosenPeriod(id), locale) : null),
  );
  // Another period or a finished job changes the dashboard, never which one is in front.
  const reload = shown.reload;
  const choose = list.reload;
  // The front page has its answers either way.
  if (list.failure) return { front: { dashboard: null, build: false }, reload, choose };
  if (!list.data) return { front: null, awaited: !!id, reload, choose };
  const settled = !id || (shown.data?.id === id) || !!shown.failure;
  return { front: settled ? { dashboard: id && shown.data?.id === id ? shown.data : null, build: !!list.data.can?.build } : null, awaited: !settled, reload, choose };
}

/** What was just done on the front page, and what takes it back. */
export interface Done {
  said: string;
  undo?: () => unknown;
}

interface Props {
  dashboard: Dashboard;
  reload: () => Promise<void>;
  editing: boolean;
  edit: () => void;
  tell: (done: Done) => void;
}

/** Moves and takes away tiles of the dashboard where it stands on the front page. */
function useArranging({ dashboard, reload, editing, edit, tell }: Props) {
  const { locale, t, why } = useCopy();
  const { id } = dashboard;
  const [gone, setGone] = useState<string[]>([]);
  const line = useRef<{ last: Promise<unknown>; waiting: number }>({ last: Promise.resolve(), waiting: 0 });
  const save = async (said: string, call: () => Promise<unknown>) => {
    const all = line.current;
    all.waiting += 1;
    tell({ said });
    const mine = all.last.then(call);
    all.last = mine.catch(() => {});
    try {
      await mine;
      tell({ said, undo: () => back(false) });
    } catch (e) {
      tell({ said: t("dash.not_saved", { why: why(e) }) });
    }
    all.waiting -= 1;
    dropOthers(id, chosenPeriod(id), locale);
    if (all.waiting) return;
    await reload();
    setGone([]);
  };
  // What somebody else changed meanwhile is asked about first, and taken back at the next press.
  const back = async (sure: boolean) => {
    try {
      const now = await dashboards.back(id, "undo", locale, sure);
      tell(now.ask ? { said: now.ask, undo: () => back(true) } : { said: now.said ?? t("dash.undone") });
    } catch (e) {
      tell({ said: why(e) });
    }
    dropOthers(id, chosenPeriod(id), locale);
    await reload();
  };
  const nameOf = (tile: string) => {
    const it = dashboard.tiles.find((x) => x.id === tile);
    return it ? tileName(it, t) : "";
  };
  const hold: Holding = {
    move(tile, to) {
      const order = movedTo(dashboard.tiles, tile, to)?.tiles.map((x) => x.id);
      return order && save(t("hold.moved", { title: nameOf(tile) }), () => dashboards.change(id, dashboard.arranged ? { move: { tile, to } } : { order }, locale));
    },
    place: (tile, to, _now, shown) => save(t("hold.moved", { title: nameOf(tile) }), () => dashboards.change(id, { move: { tile, x: to.x, y: to.y }, shown }, locale)),
    remove(tile) {
      setGone((now) => [...now, tile.id]);
      save(t("tile.removed", { title: tileName(tile, t) }), () => dashboards.removeTile(id, tile.id, locale));
    },
    removing: t("hold.off_board"),
    edit,
    shown: editing,
  };
  const board = gone.length ? { ...dashboard, tiles: dashboard.tiles.filter((x) => !gone.includes(x.id)) } : dashboard;
  return { board, hold: dashboard.can.change ? hold : null };
}

export default function FrontDashboard(props: Props) {
  const { dashboard, reload } = props;
  const { locale } = useCopy();
  const { board, hold } = useArranging(props);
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
        <BoardPages board={board} hold={hold} links plain />
        <PageChecked tiles={dashboard.tiles} signed={dashboard.signed} />
        <OneName names={dashboard.names} />
      </div>
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      <Samples names={dashboard.samples} />
    </div>
  );
}
