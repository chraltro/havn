import { useCallback, useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  dashboards,
  type Dashboard as DashboardData,
  type DashboardList,
  type Tile as TileData,
} from "../dashboards";
import { navigate } from "../route";
import ActionBar from "../parts/ActionBar";
import Button from "../parts/Button";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import PeriodPicker from "../parts/PeriodPicker";
import TileGrid, { type Edits } from "../parts/TileGrid";
import { start } from "../start";
import { useLoad } from "./useLoad";
import { useStaleChecks } from "./useStaleChecks";

export const REFRESH_POLL_MS = 3000;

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
function AddTile({ list, on, add }: { list: DashboardList | null; on: string[]; add: (slug: string) => void }) {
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
    </section>
  );
}

export default function Dashboard({ id }: { id: string }) {
  const { locale, t } = useCopy();
  const period = useRef(chosenPeriod(id));
  const [chosen, setChosen] = useState(period.current);
  const [waiting, setWaiting] = useState(false);
  const { data, setData, failure, reload } = useLoad<DashboardData>(() => dashboards.get(id, period.current, locale), [id, locale]);
  const [list, setList] = useState<DashboardList | null>(null);
  const [editing, setEditing] = useState(false);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const [removed, setRemoved] = useState<{ tile: TileData; at: number } | null>(null);
  const added = useRef<string | null>(null);

  // An empty dashboard has nothing to read, so it opens ready to be filled.
  const empty = data?.tiles.length === 0;
  const edit = !!data?.can.change && (editing || empty);
  useEffect(() => {
    if (edit && !list) dashboards.list(locale).then(setList, () => {});
  }, [edit, list, locale]);

  useStaleChecks(data?.tiles, reload);
  const updating = !!data?.tiles.some((x) => x.trust?.refresh.running);
  useEffect(() => {
    if (!updating) return;
    const timer = setInterval(reload, REFRESH_POLL_MS);
    return () => clearInterval(timer);
  }, [updating, reload]);

  useEffect(() => {
    if (!added.current) return;
    const el = document.querySelector<HTMLElement>(`[data-tile="${CSS.escape(added.current)}"]`);
    if (!el) return;
    added.current = null;
    el.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  }, [data]);

  /** Show the change at once, then save it. What could not be saved is taken back by loading again. */
  const save = useCallback(
    async (next: ((d: DashboardData) => DashboardData) | null, call: () => Promise<unknown>, again = false) => {
      setNote(null);
      if (next) setData((d) => d && next(d));
      try {
        await call();
        if (again) await reload();
      } catch (e) {
        setNote(t("dash.not_saved", { why: (e as Error).message }));
        reload();
      }
    },
    [reload, setData, t],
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
      setSaid(t("tile.moved", { title: moved.title, at: to + 1, total: tiles.length }));
      save((d) => ({ ...d, tiles }), () => dashboards.change(id, { order: tiles.map((x) => x.id) }, locale));
    },
    form(tile, form) {
      const now = data.tiles.find((x) => x.id === tile);
      const missing = form === "table" && !now?.table;
      save(missing ? null : tileNow(tile, { form }), () => dashboards.changeTile(id, tile, { form }, locale), missing);
    },
    size: (tile, size) => save(tileNow(tile, { size }), () => dashboards.changeTile(id, tile, { size }, locale)),
    // Without a name of its own the tile takes its answer's back, which the server knows.
    rename: (tile, title) =>
      save(title ? tileNow(tile, { title, named: true }) : null, () => dashboards.changeTile(id, tile, { title }, locale), !title),
    remove(tile) {
      const at = data.tiles.findIndex((x) => x.id === tile.id);
      setRemoved(tile.source === "answer" ? { tile, at } : null);
      setSaid(t("tile.removed", { title: tile.title }));
      save((d) => ({ ...d, tiles: d.tiles.filter((x) => x.id !== tile.id) }), () => dashboards.removeTile(id, tile.id, locale));
    },
  };
  const add = (slug: string) => {
    setRemoved(null);
    save(null, async () => void (added.current = (await dashboards.add(id, { answer: slug }, locale)).added), true);
  };
  const undo = () => {
    if (!removed) return;
    const { tile, at } = removed;
    setRemoved(null);
    const back = { answer: tile.answer!, form: tile.form as string, size: tile.size, title: tile.named ? tile.title : "", at };
    save(null, () => dashboards.add(id, back, locale), true);
  };
  const remove = async () => {
    try {
      await dashboards.remove(id);
      navigate("/simple/d", { replace: true });
    } catch (e) {
      setNote((e as Error).message);
      setAsking(false);
    }
  };

  const ask = async (at: number) => {
    try {
      // It is a question of its own from here on.
      if (data.can.change) await dashboards.change(id, { drop_suggestion: at }, locale);
      await start("new_question", locale, { text: data.suggestions[at] });
    } catch (e) {
      setNote((e as Error).message);
    }
  };
  const forget = (at: number) =>
    save((d) => ({ ...d, suggestions: d.suggestions.filter((_, i) => i !== at) }), () => dashboards.change(id, { drop_suggestion: at }, locale));
  const present = () => {
    // A browser that will not fill the screen still shows the page without its controls.
    document.documentElement.requestFullscreen?.().catch(() => {});
    navigate(`/simple/d/${encodeURIComponent(id)}/present`);
  };

  const undoing = removed && edit && (
    <>
      <span>{t("tile.removed", { title: removed.tile.title })}</span>
      <Button small onClick={undo}>
        {t("tile.undo")}
      </Button>
    </>
  );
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
        <TileGrid tiles={data.tiles} edits={edit ? edits : null} links>
          {edit && <AddTile list={list} on={data.tiles.flatMap((x) => x.answer ?? [])} add={add} />}
        </TileGrid>
      </div>
      {data.can.ask && data.suggestions.length > 0 && (
        <section className="sv-section">
          <h2>{t("dash.ideas")}</h2>
          <ul className="sv-rows sv-open">
            {data.suggestions.map((s, i) => (
              <li key={s}>
                <span>{s}</span>
                {data.can.change && (
                  <Button small kind="quiet" onClick={() => forget(i)}>
                    {t("action.discard")}
                  </Button>
                )}
                <Button small aria-label={t("dash.idea_named", { question: s })} onClick={() => ask(i)}>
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
            edit && (
              <button type="button" className="sv-textlink" onClick={() => setAsking(true)}>
                {t("dash.delete")}
              </button>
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
