import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Kept, sawDashboard, type Steps } from "../../api";
import { simple, StatusError } from "../api";
import { useOthers, writing } from "./useOthers";
import { dashboardPath } from "../../navigation";
import { useBoards, usePanel } from "../boards/context";
import Outline from "../boards/Outline";
import { asChosen, filtersInAddress, withFilters } from "../../filterAddress";
import { useCopy, useEngineerLink } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  forgetPeriod,
  itsOwnPeriods,
  dashboardKey,
  dropOthers,
  dashboards,
  HEIGHTS,
  allOf,
  isPicked,
  laidOut,
  movedTo,
  partsSaid,
  NOTHING_PICKED,
  readAhead,
  WIDTHS,
  type Changed,
  type Dashboard as DashboardData,
  type DashboardList,
  type Form,
  type Picked,
  type Press,
  type SavedView,
  type Tile as TileData,
} from "../dashboards";
import { Saving } from "../../charts/Held";
import type { MarkActions } from "../../charts/marks";
import type { Place } from "../../dashboardFlow";
import { navigate } from "../route";
import ActionBar from "../parts/ActionBar";
import Button from "../parts/Button";
import DeleteBoard from "../parts/DeleteBoard";
import AddOwn from "../parts/AddOwn";
import { SmallChart } from "../parts/AnswerTile";
import { Figure } from "../parts/ResultView";
import BoardPages from "../parts/BoardPages";
import ChangeBox from "../parts/ChangeBox";
import Disclosure from "../parts/Disclosure";
import FilterStrip, { withFilter } from "../parts/FilterStrip";
import GrowingName from "../parts/GrowingName";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import Logo from "../parts/Logo";
import LoadState from "../parts/LoadState";
import More from "../parts/More";
import { brought } from "../brought";
import MarkSheet, { type MarkAt } from "../parts/MarkSheet";
import Moved from "../parts/Moved";
import OneName from "../parts/OneName";
import { FilterContext, TileMarks, TileRows } from "../parts/Tile";
import Samples, { samplesText } from "../parts/Samples";
import PageChecked from "../parts/PageChecked";
import PeriodPicker, { OwnChoice, usePeriodSpan } from "../parts/PeriodPicker";
import ThemePanel from "../parts/ThemePanel";
import { useAllChecked } from "../parts/Tile";
import { withPlaced } from "../parts/placing";
import { usePaper } from "../../print/Paper";
import { simpleBoard } from "../../print/simpleBoard";
import { tileName, type Edits, type Holding } from "../parts/TileGrid";
import { start } from "../start";
import { hasBackground, themed, type Theme } from "../themes";
import { period as named } from "../format";
import type { AnswerCard } from "../types";
import { useLoad } from "./useLoad";
import { useStaleChecks } from "./useStaleChecks";
import { useProgress } from "./useProgress";
import { reducedMotion } from "../motion";

/** How long a new tile is marked, so that the eye finds it. */
const NEW_MS = 2500;

/** Goes to a page of the dashboard, where they all stand below each other. */
const showPage = (id: string) => document.querySelector(`[data-page="${CSS.escape(id)}"]`)?.scrollIntoView?.({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });

type NewTile = { answer: string } | { text: string } | { picture: string; title: string };

/** What an answer looks like, small: its chart, or its number when it has none. */
function Preview({ answer }: { answer: AnswerCard }) {
  const { headline } = answer;
  const drawn = headline && !headline.impossible && (headline.picture?.rows.length || headline.periods.length > 1);
  return drawn ? <SmallChart answer={answer} height={90} /> : headline ? <Figure headline={headline} /> : null;
}

/** The answers that are not on the dashboard yet, one press each, with what each of them looks like. */
function AddTile({ list, on, add, id }: { list: DashboardList | null; on: string[]; add: (tile: NewTile) => void; id: string }) {
  const { locale, t } = useCopy();
  const [cards, setCards] = useState(new Map<string, AnswerCard>());
  useEffect(() => {
    let here = true;
    simple
      .home(locale)
      .then((home) => here && setCards(new Map(home.answers.map((a) => [a.slug, a]))))
      // Without the pictures the names are there as before.
      .catch(() => {});
    return () => {
      here = false;
    };
  }, [locale]);
  if (!list) return null;
  const left = list.answers.filter((a) => !on.includes(a.slug));
  return (
    <section className="sv-tile sv-tile-add">
      <h2>{t("dash.add")}</h2>
      {left.length ? (
        <ul className="sv-previews">
          {left.map((a) => (
            <li key={a.slug}>
              <h3>{a.title}</h3>
              <div className="sv-preview-of" aria-hidden inert>
                {cards.get(a.slug) && <Preview answer={cards.get(a.slug)!} />}
              </div>
              <Button small aria-label={t("dash.add_named", { title: a.title })} onClick={() => add({ answer: a.slug })}>
                {t("action.add")}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="sv-small">{t(list.answers.length ? "dash.add_all_used" : "dash.need_answer")}</p>
      )}
      <div className="sv-tile-add-own">
        {list.answers.length > 0 && (
          <Link className="sv-textlink" href={`/simple/figure?to=${encodeURIComponent(id)}`}>
            {t("figure.make")}
          </Link>
        )}
        <AddOwn add={add} />
      </div>
    </section>
  );
}

interface Props {
  id: string;
  /** The tiles on it, or none where it could not be read, for the page it stands on. */
  onTiles?: (tiles: TileData[]) => void;
  /** What follows right after the tiles, on a board. */
  children?: ReactNode;
}

export default function Dashboard({ id, onTiles, children }: Props) {
  const boards = useBoards();
  const panel = usePanel();
  // One beside the board that is looked at reads its numbers, and does nothing else until it is its turn.
  const on = !panel || panel.on;
  /** It has been looked at: one beside the page on the screen has shown nobody its numbers yet. */
  const [shown, setShown] = useState(on);
  if (on && !shown) setShown(true);
  const { ShowSomebody } = brought();
  const { locale, t, why } = useCopy();
  const engineer = useEngineerLink();
  const moreButton = useRef<HTMLButtonElement>(null);
  const period = useRef(chosenPeriod(id));
  const [chosen, setChosen] = useState(period.current);
  const [waiting, setWaiting] = useState(false);
  const picked = useRef<Picked>(on ? { ...NOTHING_PICKED, filters: filtersInAddress() } : NOTHING_PICKED);
  const [chose, setChose] = useState(picked.current);
  const [page, setPage] = useState<string | null>(null);
  const [rowsOf, setRowsOf] = useState<MarkAt | null>(null);
  const { data, setData, failure, reload, interrupt } = useLoad<DashboardData>(
    () => dashboards.get(id, period.current, locale, picked.current),
    [id, locale],
    () => dashboardKey(id, period.current, locale, picked.current),
  );
  const [list, setList] = useState<DashboardList | null>(null);
  const [editing, setEditing] = useState(() => on && !!(window.history.state as { edit?: boolean } | null)?.edit);
  /** Something was moved or taken off by holding it, which can be undone at once. */
  const [held, setHeld] = useState(false);
  const [asking, setAsking] = useState(false);
  const wasAsking = useRef(false);
  useEffect(() => {
    if (wasAsking.current && !asking) moreButton.current?.focus();
    wasAsking.current = asking;
  }, [asking]);
  const [starting, setStarting] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  const [asked, setAsked] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const added = useRef<string | null>(null);

  // An empty dashboard has nothing to read, so it opens ready to be filled.
  const empty = data?.tiles.length === 0;
  const eachItsOwn = !!data && itsOwnPeriods(data, chosenPeriod(id));
  const edit = !!data?.can.change && (editing || empty);
  // Filling it is more than one answer: it stays open for the next until Done.
  useEffect(() => {
    if (empty) setEditing(true);
  }, [empty]);
  useEffect(() => {
    if (edit && !list) dashboards.list(locale).then(setList, () => {});
  }, [edit, list, locale]);

  useEffect(() => {
    if (data || failure) onTiles?.(data?.tiles ?? []);
  }, [data, failure, onTiles]);
  const still = boards?.setStill;
  useEffect(() => {
    if (!panel || !on) return;
    still?.(edit && !empty);
    return () => still?.(false);
  }, [panel, on, edit, empty, still]);

  useStaleChecks(on ? data?.tiles : undefined, reload);
  const updating = !!data?.refresh.running;
  const [by, setOthers] = useState<Steps["others"] | null>(null);
  useEffect(() => sawDashboard(id, data?.steps), [id, data?.steps]);
  // What others do meanwhile comes on by itself, but not under the hands of somebody who is writing.
  useOthers(id, on ? data?.steps?.rev : undefined, locale, (steps) => {
    if (line.current.waiting || writing() || document.documentElement.dataset.lifting !== undefined) return;
    setOthers(steps.others);
    return reload();
  });
  const ahead = useRef(data);
  ahead.current = data;
  const shownPeriod = data?.period.id;
  useEffect(() => {
    if (!on || !ahead.current || !shownPeriod || updating || edit || isPicked(picked.current)) return;
    return readAhead(ahead.current, locale);
  }, [on, shownPeriod, updating, edit, locale]);
  useProgress(updating && on, () => dashboards.progress(id), reload, (refresh) => setData((d) => d && { ...d, refresh }));
  // Said to whoever saw it start.
  const [fresh, setFresh] = useState(false);
  const [updates, setUpdates] = useState(0);
  /** How many answers the last update changed, when that is known. */
  const [changed, setChanged] = useState<number | null>(null);
  const wasUpdating = useRef(false);
  useEffect(() => {
    if (updating) {
      setFresh(false);
      setChanged(null);
    } else if (wasUpdating.current) {
      setFresh(true);
      setUpdates((n) => n + 1);
    }
    wasUpdating.current = updating;
  }, [updating]);

  useEffect(() => {
    if (!added.current) return;
    const el = document.querySelector<HTMLElement>(`[data-tile="${CSS.escape(added.current)}"]`);
    if (!el) return;
    added.current = null;
    el.scrollIntoView?.({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
    el.dataset.new = "";
    setTimeout(() => delete el.dataset.new, NEW_MS);
  }, [data]);

  /**
   * Show the change at once, then save it. Changes are sent one after another,
   * and the page is read again when the last has been: a reading asked for
   * before a change would put the page back to how it was. What could not be
   * saved is taken back by that reading.
   */
  const line = useRef<{ last: Promise<unknown>; waiting: number; read: boolean }>({ last: Promise.resolve(), waiting: 0, read: false });
  const [saving, setSaving] = useState(false);
  const save = useCallback(
    async (next: ((d: DashboardData) => DashboardData) | null, call: () => Promise<unknown>, again = false) => {
      const all = line.current;
      setSaving(true);
      setNote(null);
      setAsked(null);
      setOthers(null);
      if (interrupt()) all.read = true;
      if (next) setData((d) => d && next(d));
      all.waiting += 1;
      const mine = all.last.then(call);
      all.last = mine.catch(() => {});
      try {
        const now = await mine;
        if (now && typeof now === "object" && "steps" in now) {
          const { steps, own_places, arranged, places, pages } = now as Changed;
          if (steps?.others) {
            all.read = true;
            setOthers(steps.others);
          }
          // With more changes on their way the page has them already, and this answer has not.
          setData((d) => d && (all.waiting > 1 ? { ...d, steps } : laidOut({ ...d, steps, own_places, arranged, places, pages })));
        }
        if (again) all.read = true;
      } catch (e) {
        // The version that was chosen instead is on the page once it is read again.
        if (!(e instanceof Kept)) setNote(t("dash.not_saved", { why: why(e) }));
        all.read = true;
      }
      all.waiting -= 1;
      if (all.waiting) return;
      dropOthers(id, period.current, locale);
      if (all.read) {
        all.read = false;
        await reload();
      }
      if (!all.waiting) setSaving(false);
    },
    [id, interrupt, locale, reload, setData, t, why],
  );

  const shownFor = usePeriodSpan();
  const allChecked = useAllChecked();
  const [paper, print] = usePaper(locale, () =>
    data && !empty ? simpleBoard(locale, data, { said: shownFor(data.period), foot: [allChecked(data.tiles), samplesText(t, data.samples)], picked: chose, open: page }) : null,
  );
  // A change made in the engineer view, or by somebody else, is asked about once and taken back at the next press.
  const [sure, setSure] = useState<"undo" | "redo" | null>(null);
  const back = useCallback(
    (way: "undo" | "redo") => {
      const again = sure === way;
      setSure(null);
      save(
        null,
        async () => {
          const now = await dashboards.back(id, way, locale, again);
          if (now.ask) setSure(way);
          setAsked(now.ask ?? null);
          setSaid(now.ask ? "" : (now.said ?? t(way === "undo" ? "dash.undone" : "dash.redone")));
          return now;
        },
        true,
      );
    },
    [id, locale, save, sure, t],
  );
  const [undoes, redoes] = [data?.steps?.undo ?? 0, data?.steps?.redo ?? 0];
  const typed = useRef(false);
  useEffect(() => {
    const note = (e: Event) => void (typed.current = e.type === "input" && (e.target as HTMLElement).matches("textarea, input:not([type=checkbox])"));
    const on = ["focusin", "input"];
    on.forEach((kind) => document.addEventListener(kind, note));
    return () => on.forEach((kind) => document.removeEventListener(kind, note));
  }, []);
  useEffect(() => {
    if (!edit || !on) return;
    const press = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      const way = !(e.ctrlKey || e.metaKey) || e.altKey ? null : key === "z" ? (e.shiftKey ? "redo" : "undo") : key === "y" ? "redo" : null;
      // In a field somebody has typed in the browser takes back what was typed.
      if (!way || typed.current) return;
      if (!(way === "undo" ? undoes : redoes)) return;
      e.preventDefault();
      back(way);
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [back, edit, on, redoes, undoes]);

  const latest = useRef<(next: Picked) => Promise<void>>(async () => {});
  const others = data?.pages;
  /** What the card of a mark offers: its rows, the page with only that, and another page with it. */
  const marks = useCallback(
    (tile: TileData): MarkActions =>
      (column, value, name) => {
        const only = () => {
          const { clicks, ...rest } = picked.current;
          return latest.current({ ...rest, clicks: [...clicks.filter((c) => c.widget !== tile.id && c.column !== column), { widget: tile.id, column, value: value as Press["value"] }] });
        };
        const here = picked.current.clicks.some((c) => c.widget === tile.id && c.column === column && c.value === value);
        return [
          { label: t("mark.rows"), run: () => setRowsOf({ tile: tile.id, title: tile.title, column, value, name }) },
          ...(here ? [] : [{ label: t("mark.only"), run: () => void only() }]),
          ...((others ?? []).length < 2 ? [] : others!.filter((p) => p.id !== (tile.page ?? others![0].id)).map((p) => ({ label: t("mark.page", { page: p.name }), run: () => (setPage(p.id), void only().then(() => showPage(p.id))) }))),
        ];
      },
    [t, others],
  );

  const openRows = useCallback((tile: TileData, at: Omit<MarkAt, "tile" | "title">) => setRowsOf({ tile: tile.id, title: tile.title, ...at }), []);

  const starts = data?.starts;
  const filterPage = useMemo(
    () => ({
      picked: chose.filters,
      clicks: chose.clicks,
      set: (column: string, value: unknown) => void latest.current(withFilter({ starts }, picked.current, column, value)),
      load: (filter: string) => dashboards.options(id, filter),
    }),
    [chose, id, starts],
  );

  // The address bar is the board's that is looked at: it gets back what was chosen here, unless it says something itself.
  const wasOn = useRef(on);
  useEffect(() => {
    const came = on && !wasOn.current;
    wasOn.current = on;
    if (!came) return;
    if ((window.history.state as { edit?: boolean } | null)?.edit) setEditing(true);
    const asked = filtersInAddress();
    if (Object.keys(asked).length) void latest.current({ ...picked.current, filters: asked });
    else if (isPicked(picked.current)) window.history.replaceState(window.history.state, "", withFilters(window.location.pathname + window.location.search, picked.current.filters));
  }, [on]);

  if (!data)
    return (
      <>
        {panel && !failure ? <Outline /> : <LoadState failure={failure} retry={reload} />}
        {failure && children}
      </>
    );

  const pick = async (next: string | null, all = edit) => {
    const usual = next === null || (next === data.usual_period && !data.own_periods);
    setChosen(next ?? data.usual_period ?? null);
    setWaiting(true);
    if (all || usual) {
      // The dashboard's own, for everybody who has not chosen one.
      period.current = null;
      forgetPeriod(id);
    } else {
      period.current = next;
      choosePeriod(id, next);
    }
    if (all && !usual) {
      await save(null, () => dashboards.change(id, { period: next }, locale), true);
      setWaiting(false);
      return;
    }
    await reload();
    setWaiting(false);
  };
  const choose = async (next: Picked) => {
    setChose(next);
    picked.current = next;
    window.history.replaceState(window.history.state, "", withFilters(window.location.pathname + window.location.search, next.filters));
    setWaiting(true);
    await reload();
    setWaiting(false);
  };
  latest.current = choose;
  const view = (v: SavedView | null) => {
    if (v?.period !== undefined && v?.period !== null) {
      const to = v.period || null;
      period.current = to === data.usual_period && !data.own_periods ? null : to;
      if (period.current) choosePeriod(id, period.current);
      else forgetPeriod(id);
      setChosen(to ?? data.usual_period ?? null);
    }
    choose(v ? { filters: asChosen(v.filters, data.starts), clicks: v.clicks, parameters: v.parameters } : allOf(data));
  };
  const placedNow = (places: Record<string, Place>) => (d: DashboardData) =>
    laidOut({ ...d, arranged: true, places: { ...d.places, ...Object.fromEntries(Object.entries(places).map(([k, p]) => [k, { ...p, page: d.places?.[k]?.page ?? null }])) } });
  const tileNow = (tile: string, change: Partial<TileData>) => (d: DashboardData) => ({
    ...d,
    tiles: d.tiles.map((x) => (x.id === tile ? { ...x, ...change } : x)),
  });
  /** Its page with one tile given another size; what is in the way moves down. */
  const resized = (tile: string, to: Place) => {
    const on = data.tiles.filter((x) => x.page === data.tiles.find((y) => y.id === tile)?.page && x.place);
    return withPlaced(on, Object.fromEntries(on.map((x) => [x.id, x.place!])), tile, to);
  };
  const edits: Edits = {
    move(tile, to, shown) {
      const there = movedTo(data.tiles, tile, to);
      if (!there) return;
      const { tiles } = there;
      setSaid(t("tile.moved", { title: tileName(there.moved, t), at: to + 1, total: there.total }));
      // Where it lands among tiles that have places is worked out on the server, and the page goes along when the answer comes.
      return save(data.arranged ? null : (d) => ({ ...d, tiles }), () =>
        dashboards.change(id, data.arranged || shown ? { move: { tile, to }, shown } : { order: tiles.map((x) => x.id) }, locale),
      );
    },
    place(tile, to, now, shown) {
      setSaid(t("w" in to ? "tile.sized" : "tile.placed", { title: tileName(data.tiles.find((x) => x.id === tile)!, t) }));
      return save(placedNow(now), () => ("w" in to ? dashboards.changeTile(id, tile, { w: to.w, h: to.h, shown }, locale) : dashboards.change(id, { move: { tile, x: to.x, y: to.y }, shown }, locale)));
    },
    page: (tile, to) => save(null, () => dashboards.change(id, { move: { tile, page: to } }, locale)),
    form(tile, form) {
      const now = data.tiles.find((x) => x.id === tile);
      // A figure and one number over time or per name are here already; the server works the rest out.
      const several = !!now?.also?.length;
      const missing = !(form === "figure" || (form === "table" && now?.table) || (!several && ["line", "column", "bars"].includes(form)));
      save(missing ? null : tileNow(tile, { form: form as Form, way: form, made: null }), () => dashboards.changeTile(id, tile, { form }, locale), missing);
    },
    // Other figures, and often another title, which the server knows.
    step: (tile, step) => save(null, () => dashboards.changeTile(id, tile, { step }, locale), true),
    size(tile, size, shown) {
      const own = data.tiles.find((x) => x.id === tile)?.place;
      const w = WIDTHS[size];
      // Too wide for where it stands, it gets another place, which the server finds.
      const fits = data.arranged && own && own.x + w - 1 <= 24;
      save(fits ? placedNow(resized(tile, { ...own, w })) : null, () => dashboards.changeTile(id, tile, { size, shown }, locale));
    },
    height(tile, height) {
      const own = data.tiles.find((x) => x.id === tile)?.place;
      const next = data.arranged && own ? placedNow(resized(tile, { ...own, h: HEIGHTS[height] })) : tileNow(tile, { height });
      save(next, () => dashboards.changeTile(id, tile, { height }, locale));
    },
    text: (tile, text) => save(tileNow(tile, { text }), () => dashboards.changeTile(id, tile, { text }, locale)),
    rows: (tile, rows) => save(null, () => dashboards.changeTile(id, tile, { rows }, locale), true),
    along: (tile, along) => save(null, () => dashboards.changeTile(id, tile, { along }, locale), true),
    rest: (tile, rest) => save(null, () => dashboards.changeTile(id, tile, { rest }, locale), true),
    order: (tile, order) => save(null, () => dashboards.changeTile(id, tile, { order }, locale), true),
    look: (tile, look) => save(null, () => dashboards.changeTile(id, tile, { look }, locale), true),
    // Without a name of its own the tile takes its answer's back, which the server knows.
    rename: (tile, title) =>
      save(title ? tileNow(tile, { title, named: true }) : null, () => dashboards.changeTile(id, tile, { title }, locale), !title),
    remove(tile) {
      setSaid(t("tile.removed", { title: tileName(tile, t) }));
      save((d) => ({ ...d, tiles: d.tiles.filter((x) => x.id !== tile.id) }), () => dashboards.removeTile(id, tile.id, locale));
    },
  };
  const hold: Holding = {
    move: (...to) => (setHeld(true), edits.move(...to)),
    place: (...to) => (setHeld(true), edits.place(...to)),
    remove: (tile) => (setHeld(true), edits.remove(tile)),
    removing: t("hold.off_board"),
    edit: () => setEditing(true),
  };
  const add = (tile: NewTile) => {
    save(
      null,
      async () => {
        const now = await dashboards.add(id, { ...tile, ...(page ? { page } : {}) }, locale);
        added.current = now.added;
        return now;
      },
      true,
    );
  };
  const copy = async () => {
    try {
      const made = await dashboards.copy(id, locale);
      navigate(`/simple/d/${encodeURIComponent(made.id)}`);
    } catch (e) {
      setNote(why(e));
    }
  };
  const dress = (theme: Theme) => save((d) => ({ ...d, theme }), () => dashboards.change(id, { theme }, locale));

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

  const changeBox = data.can.ask && <ChangeBox key="say" busy={starting} onAsk={ask} />;
  // The same dashboard, where its charts and their SQL are edited by hand.
  const inEngineer = !!engineer && data.can.change;
  const toFront = async (on: boolean) => {
    setNote(null);
    try {
      await dashboards.onFront(id, on);
      setData((d) => d && { ...d, front: on });
      setNote(t(on ? "answer.on_front" : "answer.off_front"));
      boards?.renamed();
    } catch (e) {
      setNote(why(e));
    }
  };
  // What is done to the dashboard as a whole, in one place on every screen.
  const more = (
    <More
      button={moreButton}
      items={[
        !empty && !edit && { label: t("dash.present"), onPick: present },
        data.can.refresh && load.jobs > 0 && !edit && { label: t("answer.refresh"), off: updating, onPick: () => void refresh() },
        !empty && { label: t("report.print"), onPick: print },
        !empty && { label: t(data.front ? "dash.off_front" : "dash.front"), onPick: () => void toFront(!data.front) },
        data.can.change && !empty && { label: t("dash.copy"), onPick: copy },
        data.can.change &&
          !empty && { label: t("dash.report"), href: `/simple/reports/new?${new URLSearchParams({ board: id, period: data.period.id })}` },
        inEngineer && { label: t("dash.engineer"), href: withFilters(dashboardPath(id, { edit: true }), chose.filters) },
        inEngineer &&
          !empty &&
          (edit || data.own_places) && {
            label: t("dash.own_arrangement"),
            on: !!data.own_places,
            title: t("dash.own_arrangement_hint"),
            onPick: () => save(null, () => dashboards.change(id, { own_arrangement: !data.own_places }, locale), true),
          },
        data.can.change && { label: t("dash.delete"), danger: true, onPick: () => setAsking(true) },
      ]}
    />
  );
  const checked = allChecked(data.tiles);
  const yours = partsSaid(data.tiles);
  const tileEditor = (tile: TileData) => withFilters(dashboardPath(id, { widget: tile.id }), chose.filters);
  // Why no figure says how it stands against the period before.
  const begins = data.tiles.some((x) => x.change) ? null : data.tiles.map((x) => x.begins).find(Boolean);
  const status = updating
    ? t(load.total > 1 ? "dash.refreshing_of" : "dash.refreshing", { done: load.done, total: load.total })
    : load.failed.length > 0
      ? data.can.refresh && t("dash.refresh_failed", { sources: load.failed.join(", ") })
      : fresh && t(changed === null ? "dash.refreshed" : changed === 0 ? "dash.refreshed_none" : changed === 1 ? "dash.refreshed_one" : "dash.refreshed_some", { count: changed ?? 0 });
  // On a board the tiles are what there is, from edge to edge, and what is done to them stands under them.
  const field = !!panel && !edit;
  const acts = (
    <>
      {data.can.change && !edit && !asking && (
        <button type="button" className="sv-textlink sv-small" onClick={() => setEditing(true)}>
          {t("dash.change")}
        </button>
      )}
      {ShowSomebody && data.can.share && !empty && !edit && (
        <ShowSomebody as="link" kind="dashboard" about={id} title={data.title} say={setNote} />
      )}
      {more}
    </>
  );
  const strip = !empty && <FilterStrip board={data} picked={chose} onPick={choose} onView={view} />;
  const ownChoice = !empty && (!edit || !!chosenPeriod(id)) && !waiting && !eachItsOwn && (
    <OwnChoice
      period={data.period}
      usual={data.usual_period}
      mine={data.own_periods && !!chosenPeriod(id)}
      onPick={(next) => void pick(next)}
      onBack={() => pick(null)}
      onAll={data.can.change ? () => pick(data.period.id, true) : undefined}
    />
  );
  const notes = (
    <>
      {by && (
        <p className="sv-small" role="status">
          {t(by.undone ? "dash.others_undid" : "dash.others", { who: by.who, what: by.what })}
        </p>
      )}
      {data.waits && !updating && <p className="sv-small">{t("dash.waits")}</p>}
      {!empty && !edit && yours.map((said) => <p key={said} className="sv-small">{said}</p>)}
    </>
  );
  const tiles = (
    <div className={`sv-board${hasBackground(data.theme) ? " sv-themed" : ""}`} style={themed(data.theme)}>
      <FilterContext.Provider value={filterPage}>
      <TileRows.Provider value={edit ? null : openRows}>
      <TileMarks.Provider value={edit ? null : marks}>
      <Saving.Provider value={saving}>
        <BoardPages board={data} page={page} onPage={setPage} edits={edit ? edits : null} hold={data.can.change ? hold : null} links quiet editor={inEngineer ? tileEditor : null}>
          {edit && <AddTile list={list} on={data.tiles.flatMap((x) => x.answer ?? [])} add={add} id={id} />}
        </BoardPages>
      </Saving.Provider>
      </TileMarks.Provider>
      </TileRows.Provider>
      </FilterContext.Provider>
    </div>
  );
  const under = (
    <>
      {checked && <p className="sv-front-checked sv-small">{checked}</p>}
      {!edit && !empty && (
        <div className="sv-noprint sv-moved">
          <Moved answers={shown ? [...new Set(data.tiles.flatMap((x) => x.answer ?? []))] : []} updates={updates} onFound={setChanged} />
        </div>
      )}
      <PageChecked tiles={data.tiles} signed={data.signed} sign={data.can.change ? (on) => save(null, () => dashboards.change(id, { checked: on }, locale), true) : undefined} />
      {begins && <p className="sv-small">{t("front.begins", { month: named(locale, begins, "month") })}</p>}
      <Samples names={data.samples} />
      {!edit && <OneName names={data.names} />}
      {/* On a board the field to ask in is in the bar. What is written to change the board is behind "Change", with the rest of it. */}
      {!edit && !field && changeBox}
    </>
  );
  return (
    <div className={`sv-page sv-dash${field ? " hb-page" : ""}`}>
      {paper}
      {field ? (
        <>
          <Heading name={data.title} hidden />
          <div className="hb-pad">
            {!empty && <PeriodPicker period={data.period} chosen={waiting && chosen ? chosen : data.period.id} own={eachItsOwn} onPick={(next) => void pick(next)} slot={on ? (boards?.period ?? null) : null} />}
            {strip}
            {notes}
          </div>
          {empty && <p className="sv-lead hb-pad">{t("dash.empty_reader")}</p>}
          <div aria-busy={waiting} data-waiting={waiting ? "" : undefined}>
            {tiles}
          </div>
          {children}
          <div className="hb-pad hb-under">
            {ownChoice}
            {under}
            <div className="sv-dash-tools">{acts}</div>
          </div>
        </>
      ) : (
        <>
          <div className="sv-dash-head sv-wide">
            {edit ? (
              <>
                <Heading name={data.title} hidden />
                <GrowingName
                  className="sv-title-input"
                  label={t("dash.name")}
                  name={data.title}
                  maxLength={80}
                  autoFocus={!window.matchMedia?.("(pointer: coarse)").matches}
                  save={(title) => {
                    setSaid(t("dash.name_saved"));
                    save((d) => ({ ...d, title }), () => dashboards.change(id, { title }, locale).finally(() => boards?.renamed()));
                  }}
                />
              </>
            ) : (
              <>
                <Logo />
                <Heading name={data.title} />
              </>
            )}
            <div className="sv-dash-tools">
              {!empty && <PeriodPicker period={data.period} chosen={waiting && chosen ? chosen : data.period.id} own={eachItsOwn} onPick={(next) => void pick(next)} />}
              {acts}
            </div>
            {strip}
            {ownChoice}
            {notes}
            {edit && !empty && <p className="sv-small">{t("period.for_all")}</p>}
            {edit && !empty && (
              <Disclosure label={t("theme.look")}>
                <ThemePanel theme={data.theme ?? null} change={dress} />
              </Disclosure>
            )}
          </div>
          {empty && <p className="sv-lead">{t(edit ? "dash.empty" : "dash.empty_reader")}</p>}
          <div className="sv-wide" aria-busy={waiting} data-waiting={waiting ? "" : undefined}>
            {edit && changeBox}
            {tiles}
            {under}
          </div>
        </>
      )}
      {data.can.ask && data.suggestions.length > 0 && (
        <section className={field ? "sv-section hb-pad" : "sv-section"}>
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
      {rowsOf && <MarkSheet at={rowsOf} load={({ tile, column, value, also }) => dashboards.rows(id, tile, { column, value, also }, period.current, picked.current, locale)} onClose={() => setRowsOf(null)} />}
      <p className="sv-sr" role="status">
        {said}
      </p>
      {asking ? (
        <DeleteBoard
          id={id}
          keep={() => setAsking(false)}
          gone={() => navigate("/simple/d", { replace: true, state: { deleted: id } })}
          failed={(e) => {
            setNote(why(e));
            setAsking(false);
          }}
        />
      ) : (
        <ActionBar
          note={note ?? asked ?? undefined}
          left={
            edit ? (
              <span aria-hidden>{said}</span>
            ) : (
              <>
                {held ? <span aria-hidden>{said}</span> : <span role="status">{status}</span>}
                {data.can.refresh && load.failed.length > 0 && !updating && (
                  <button type="button" className="sv-textlink" onClick={refresh}>
                    {t("action.retry")}
                  </button>
                )}
              </>
            )
          }
        >
          {(edit || held) && !!data.steps?.undo && (
            <Button key="undo" title={data.steps.undo_what} onClick={() => back("undo")}>
              {t("tile.undo")}
            </Button>
          )}
          {edit && !!data.steps?.redo && (
            <Button key="redo" title={data.steps.redo_what} onClick={() => back("redo")}>
              {t("dash.redo")}
            </Button>
          )}
          {edit && !empty && (
            <Button key="done" kind="primary" onClick={() => setEditing(false)}>
              {t("dash.done")}
            </Button>
          )}
        </ActionBar>
      )}
    </div>
  );
}
