import { useCallback, useEffect, useRef, useState } from "react";
import { StatusError } from "../api";
import { dashboardPath } from "../../navigation";
import { useCopy, useEngineerLink } from "../context";
import { useNarrow } from "../motion";
import {
  chosenPeriod,
  choosePeriod,
  dashboardKey,
  dropOthers,
  dashboards,
  readAhead,
  type Dashboard as DashboardData,
  type DashboardList,
  type Tile as TileData,
} from "../dashboards";
import { navigate } from "../route";
import ActionBar from "../parts/ActionBar";
import Button from "../parts/Button";
import ChangeBox from "../parts/ChangeBox";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import PeriodPicker from "../parts/PeriodPicker";
import TileGrid, { tileName, type Edits } from "../parts/TileGrid";
import { start } from "../start";
import { useLoad } from "./useLoad";
import { useStaleChecks } from "./useStaleChecks";
import { useProgress } from "./useProgress";

function EditedTitle({ title, rename }: { title: string; rename: (title: string) => void }) {
  const { t } = useCopy();
  const [name, setName] = useState(title);
  useEffect(() => setName(title), [title]);
  const save = () => {
    const next = name.trim();
    if (!next) setName(title);
    else if (next !== title) rename(next);
  };
  return (
    <input
      className="sv-title-input"
      aria-label={t("dash.name")}
      value={name}
      maxLength={80}
      autoFocus={!window.matchMedia?.("(pointer: coarse)").matches}
      onFocus={(e) => e.target.select()}
      onChange={(e) => setName(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") setName(title);
      }}
    />
  );
}

/** The answers that are not on the dashboard yet, one press each. */
function AddTile({ list, on, add, id }: { list: DashboardList | null; on: string[]; add: (slug: string) => void; id: string }) {
  const { t } = useCopy();
  if (!list) return null;
  const left = list.answers.filter((a) => !on.includes(a.slug));
  return (
    <section className="sv-tile sv-tile-add">
      <h2>{t("dash.add")}</h2>
      {left.length ? (
        <ul className="sv-rows">
          {left.map((a) => (
            <li key={a.slug}>
              <span>{a.title}</span>
              <Button small aria-label={t("dash.add_named", { title: a.title })} onClick={() => add(a.slug)}>
                {t("action.add")}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="sv-small">{t(list.answers.length ? "dash.add_all_used" : "dash.need_answer")}</p>
      )}
      {list.answers.length > 0 && (
        <p className="sv-tile-add-own">
          <Link className="sv-textlink" href={`/simple/figure?to=${encodeURIComponent(id)}`}>
            {t("figure.make")}
          </Link>
        </p>
      )}
    </section>
  );
}

export default function Dashboard({ id }: { id: string }) {
  const { locale, t, why } = useCopy();
  const engineer = useEngineerLink();
  const narrow = useNarrow();
  const period = useRef(chosenPeriod(id));
  const [chosen, setChosen] = useState(period.current);
  const [waiting, setWaiting] = useState(false);
  const { data, setData, failure, reload, interrupt } = useLoad<DashboardData>(
    () => dashboards.get(id, period.current, locale),
    [id, locale],
    () => dashboardKey(id, period.current, locale),
  );
  const [list, setList] = useState<DashboardList | null>(null);
  const [editing, setEditing] = useState(false);
  const [asking, setAsking] = useState(false);
  const [starting, setStarting] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const [removed, setRemoved] = useState<TileData | null>(null);
  const added = useRef<string | null>(null);

  // An empty dashboard has nothing to read, so it opens ready to be filled.
  const empty = data?.tiles.length === 0;
  const edit = !!data?.can.change && (editing || empty);
  // Filling it is more than one answer: it stays open for the next until Done.
  useEffect(() => {
    if (empty) setEditing(true);
  }, [empty]);
  useEffect(() => {
    if (edit && !list) dashboards.list(locale).then(setList, () => {});
  }, [edit, list, locale]);

  useStaleChecks(data?.tiles, reload);
  const updating = !!data?.refresh.running;
  const ahead = useRef(data);
  ahead.current = data;
  const shownPeriod = data?.period.id;
  useEffect(() => {
    if (!ahead.current || !shownPeriod || updating || edit) return;
    return readAhead(ahead.current, locale);
  }, [shownPeriod, updating, edit, locale]);
  useProgress(updating, () => dashboards.progress(id), reload, (refresh) => setData((d) => d && { ...d, refresh }));
  // Said to whoever saw it start.
  const [fresh, setFresh] = useState(false);
  const wasUpdating = useRef(false);
  useEffect(() => {
    if (updating) setFresh(false);
    else if (wasUpdating.current) setFresh(true);
    wasUpdating.current = updating;
  }, [updating]);

  useEffect(() => {
    if (!added.current) return;
    const el = document.querySelector<HTMLElement>(`[data-tile="${CSS.escape(added.current)}"]`);
    if (!el) return;
    added.current = null;
    el.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [data]);

  /**
   * Show the change at once, then save it. Changes are sent one after another,
   * and the page is read again when the last has been: a reading asked for
   * before a change would put the page back to how it was. What could not be
   * saved is taken back by that reading.
   */
  const line = useRef<{ last: Promise<unknown>; waiting: number; read: boolean }>({ last: Promise.resolve(), waiting: 0, read: false });
  const save = useCallback(
    async (next: ((d: DashboardData) => DashboardData) | null, call: () => Promise<unknown>, again = false) => {
      const all = line.current;
      setNote(null);
      if (interrupt()) all.read = true;
      if (next) setData((d) => d && next(d));
      all.waiting += 1;
      const mine = all.last.then(call);
      all.last = mine.catch(() => {});
      try {
        await mine;
        if (again) all.read = true;
      } catch (e) {
        setNote(t("dash.not_saved", { why: why(e) }));
        all.read = true;
      }
      all.waiting -= 1;
      if (all.waiting) return;
      dropOthers(id, period.current, locale);
      if (!all.read) return;
      all.read = false;
      await reload();
    },
    [id, interrupt, locale, reload, setData, t],
  );

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const pick = async (next: string) => {
    period.current = next;
    setChosen(next);
    choosePeriod(id, next);
    setWaiting(true);
    await reload();
    setWaiting(false);
  };
  const tileNow = (tile: string, change: Partial<TileData>) => (d: DashboardData) => ({
    ...d,
    tiles: d.tiles.map((x) => (x.id === tile ? { ...x, ...change } : x)),
  });
  const edits: Edits = {
    move(tile, to) {
      const rest = data.tiles.filter((x) => x.id !== tile);
      const moved = data.tiles.find((x) => x.id === tile);
      if (!moved || to < 0 || to > rest.length) return;
      const tiles = [...rest.slice(0, to), moved, ...rest.slice(to)];
      setSaid(t("tile.moved", { title: tileName(moved, t), at: to + 1, total: tiles.length }));
      save((d) => ({ ...d, tiles }), () => dashboards.change(id, { order: tiles.map((x) => x.id) }, locale));
    },
    form(tile, form) {
      const now = data.tiles.find((x) => x.id === tile);
      // A figure and one number over time or per name are here already; the server works the rest out.
      const several = !!now?.also?.length;
      const missing = !(form === "figure" || (form === "table" && now?.table) || (!several && ["line", "column", "bars"].includes(form)));
      save(missing ? null : tileNow(tile, { form, made: null }), () => dashboards.changeTile(id, tile, { form }, locale), missing);
    },
    // Other figures, and often another title, which the server knows.
    step: (tile, step) => save(null, () => dashboards.changeTile(id, tile, { step }, locale), true),
    size: (tile, size) => save(tileNow(tile, { size }), () => dashboards.changeTile(id, tile, { size }, locale)),
    rows: (tile, rows) => save(null, () => dashboards.changeTile(id, tile, { rows }, locale), true),
    along: (tile, along) => save(null, () => dashboards.changeTile(id, tile, { along }, locale), true),
    rest: (tile, rest) => save(null, () => dashboards.changeTile(id, tile, { rest }, locale), true),
    order: (tile, order) => save(null, () => dashboards.changeTile(id, tile, { order }, locale), true),
    look: (tile, look) => save(null, () => dashboards.changeTile(id, tile, { look }, locale), true),
    // Without a name of its own the tile takes its answer's back, which the server knows.
    rename: (tile, title) =>
      save(title ? tileNow(tile, { title, named: true }) : null, () => dashboards.changeTile(id, tile, { title }, locale), !title),
    remove(tile) {
      setRemoved(tile);
      setSaid(t("tile.removed", { title: tileName(tile, t) }));
      save((d) => ({ ...d, tiles: d.tiles.filter((x) => x.id !== tile.id) }), () => dashboards.removeTile(id, tile.id, locale));
    },
  };
  const add = (slug: string) => {
    setRemoved(null);
    save(null, async () => void (added.current = (await dashboards.add(id, { answer: slug }, locale)).added), true);
  };
  const undo = () => {
    if (!removed) return;
    setRemoved(null);
    save(null, () => dashboards.restoreTile(id, removed.id, locale), true);
  };
  const remove = async () => {
    try {
      await dashboards.remove(id);
      navigate("/simple/d", { replace: true });
    } catch (e) {
      setNote(why(e));
      setAsking(false);
    }
  };

  /** Typed in, or a suggested question: what it leads to is shown before anything on the dashboard changes. */
  const ask = async (text: string) => {
    if (starting) return;
    setStarting(true);
    setNote(null);
    try {
      await start("new_dashboard", locale, { dashboard: id, ask: { text } });
    } catch (e) {
      setNote(why(e));
      setStarting(false);
    }
  };
  const forget = (idea: string) =>
    save((d) => ({ ...d, suggestions: d.suggestions.filter((s) => s !== idea) }), () => dashboards.change(id, { drop_suggestion: idea }, locale));
  const refresh = async () => {
    setNote(null);
    try {
      await dashboards.refresh(id);
      setData((d) => d && { ...d, refresh: { ...d.refresh, running: true, done: 0, total: 0, failed: [] } });
    } catch (e) {
      setNote(e instanceof StatusError && e.status === 409 ? t("answer.busy") : why(e));
    }
  };
  const { refresh: load } = data;
  const present = () => {
    // A browser that will not fill the screen still shows the page without its controls.
    document.documentElement.requestFullscreen?.().catch(() => {});
    navigate(`/simple/d/${encodeURIComponent(id)}/present`);
  };

  const undoing = removed && edit && (
    <>
      <span>{t("tile.removed", { title: tileName(removed, t) })}</span>
      <Button small onClick={undo}>
        {t("tile.undo")}
      </Button>
    </>
  );
  const changeBox = data.can.ask && <ChangeBox key="say" busy={starting} onAsk={ask} />;
  // The same dashboard, where its charts and their SQL are edited by hand.
  const inEngineer = engineer && data.can.change && (
    <Link className="sv-textlink" href={dashboardPath(id, { edit: true })}>
      {t("dash.engineer")}
    </Link>
  );
  // What is done to the dashboard as a whole. On a phone it stands under the tiles: the bar is for being done.
  const whole = data && (
    <>
      <button type="button" className="sv-textlink" onClick={() => setAsking(true)}>
        {t("dash.delete")}
      </button>
      {!!data.tiles.length &&
        (data.front ? (
          <span>{t("dash.is_front")}</span>
        ) : (
          <button
            type="button"
            className="sv-textlink"
            onClick={() => save((d) => ({ ...d, front: true }), () => dashboards.change(id, { front: true }, locale))}
          >
            {t("dash.front")}
          </button>
        ))}
      {inEngineer}
    </>
  );
  const tileEditor = (tile: TileData) => dashboardPath(id, { widget: tile.id });
  const status = updating
    ? t(load.total > 1 ? "dash.refreshing_of" : "dash.refreshing", { done: load.done, total: load.total })
    : load.failed.length > 0
      ? data.can.refresh && t("dash.refresh_failed", { sources: load.failed.join(", ") })
      : fresh && t("dash.refreshed");
  return (
    <div className="sv-page sv-dash">
      <div className="sv-dash-head sv-wide">
        {edit ? (
          <>
            <Heading name={data.title} hidden />
            <EditedTitle title={data.title} rename={(title) => save((d) => ({ ...d, title }), () => dashboards.change(id, { title }, locale))} />
          </>
        ) : (
          <Heading name={data.title} />
        )}
        {!empty && <PeriodPicker period={data.period} chosen={waiting && chosen ? chosen : data.period.id} onPick={pick} />}
      </div>
      {empty && <p className="sv-lead">{t(edit ? "dash.empty" : "dash.empty_reader")}</p>}
      <div className="sv-wide" aria-busy={waiting} data-waiting={waiting ? "" : undefined}>
        {edit && changeBox}
        <TileGrid tiles={data.tiles} edits={edit ? edits : null} links editor={inEngineer ? tileEditor : null}>
          {edit && <AddTile list={list} on={data.tiles.flatMap((x) => x.answer ?? [])} add={add} id={id} />}
        </TileGrid>
        {!edit && changeBox}
        {edit && narrow && <p className="sv-whole">{whole}</p>}
      </div>
      {data.can.ask && data.suggestions.length > 0 && (
        <section className="sv-section">
          <h2>{t("dash.ideas")}</h2>
          <ul className="sv-rows sv-open">
            {data.suggestions.map((s) => (
              <li key={s}>
                <span>{s}</span>
                {data.can.change && (
                  <Button small kind="quiet" onClick={() => forget(s)}>
                    {t("action.discard")}
                  </Button>
                )}
                <Button small disabled={starting} aria-label={t("dash.idea_named", { question: s })} onClick={() => ask(s)}>
                  {t("dash.idea_ask")}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="sv-sr" role="status">
        {said}
      </p>
      {asking ? (
        <ActionBar note={note ?? undefined} left={<span role="alert">{t("dash.delete_ask")}</span>}>
          <Button key="keep" autoFocus onClick={() => setAsking(false)}>
            {t("action.keep")}
          </Button>
          <Button kind="danger" onClick={remove}>
            {t("dash.delete")}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar
          note={note ?? (undoing || undefined)}
          left={
            edit ? (
              !narrow && whole
            ) : (
              <>
                {data.can.refresh && load.jobs > 0 && !updating && (
                  <button type="button" className="sv-textlink" onClick={refresh}>
                    {t("answer.refresh")}
                  </button>
                )}
                {inEngineer}
                <span role="status">{status}</span>
              </>
            )
          }
        >
          {edit && !empty && (
            <Button key="done" kind="primary" onClick={() => setEditing(false)}>
              {t("dash.done")}
            </Button>
          )}
          {!edit && data.can.change && (
            <Button key="change" onClick={() => setEditing(true)}>
              {t("dash.change")}
            </Button>
          )}
          {!edit && !empty && (
            <Button key="present" kind="primary" onClick={present}>
              {t("dash.present")}
            </Button>
          )}
        </ActionBar>
      )}
    </div>
  );
}
