import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { simple, StatusError } from "../api";
import { dashboardPath } from "../../navigation";
import { useCopy, useEngineerLink } from "../context";
import {
  chosenPeriod,
  choosePeriod,
  forgetPeriod,
  itsOwnPeriods,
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
import DeleteBoard from "../parts/DeleteBoard";
import AddOwn from "../parts/AddOwn";
import { SmallChart } from "../parts/AnswerTile";
import { Figure } from "../parts/ResultView";
import ChangeBox from "../parts/ChangeBox";
import Disclosure from "../parts/Disclosure";
import FrontDates from "../parts/FrontDates";
import GrowingName from "../parts/GrowingName";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import Logo from "../parts/Logo";
import LoadState from "../parts/LoadState";
import More from "../parts/More";
import ShowSomebody from "../parts/ShowSomebody";
import Moved from "../parts/Moved";
import OneName from "../parts/OneName";
import Samples from "../parts/Samples";
import PeriodPicker, { OwnChoice, usePeriodSpan } from "../parts/PeriodPicker";
import ThemePanel from "../parts/ThemePanel";
import { useAllChecked } from "../parts/Tile";
import TileGrid, { tileName, type Edits } from "../parts/TileGrid";
import { start } from "../start";
import { spanText } from "../../charts/format";
import { hasBackground, themed, type Theme } from "../themes";
import { dateText, period as named } from "../format";
import type { AnswerCard } from "../types";
import { useLoad } from "./useLoad";
import { useStaleChecks } from "./useStaleChecks";
import { useProgress } from "./useProgress";
import { reducedMotion, useNarrow } from "../motion";

/** How long a new tile is marked, so that the eye finds it. */
const NEW_MS = 2500;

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

export default function Dashboard({ id }: { id: string }) {
  const { locale, t, why } = useCopy();
  const engineer = useEngineerLink();
  const moreButton = useRef<HTMLButtonElement>(null);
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
  const wasAsking = useRef(false);
  useEffect(() => {
    if (wasAsking.current && !asking) moreButton.current?.focus();
    wasAsking.current = asking;
  }, [asking]);
  const [dating, setDating] = useState(false);
  const [starting, setStarting] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  const [said, setSaid] = useState("");
  const added = useRef<string | null>(null);

  // An empty dashboard has nothing to read, so it opens ready to be filled.
  const narrow = useNarrow();
  const [typing, setTyping] = useState(false);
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
        const now = await mine;
        if (now && typeof now === "object" && "steps" in now) {
          const { steps, own_places } = now as Pick<DashboardData, "steps" | "own_places">;
          setData((d) => d && { ...d, steps, own_places });
        }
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

  const shownFor = usePeriodSpan();
  const allChecked = useAllChecked();
  const back = useCallback(
    (way: "undo" | "redo") => {
      setSaid(t(way === "undo" ? "dash.undone" : "dash.redone"));
      save(null, () => dashboards.back(id, way, locale), true);
    },
    [id, locale, save, t],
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
    if (!edit) return;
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
  }, [back, edit, redoes, undoes]);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const pick = async (next: string | null) => {
    const usual = next === null || (next === data.usual_period && !data.own_periods);
    setChosen(next ?? data.usual_period ?? null);
    setWaiting(true);
    if (edit || usual) {
      // The dashboard's own, for everybody who has not chosen one.
      period.current = null;
      forgetPeriod(id);
    } else {
      period.current = next;
      choosePeriod(id, next);
    }
    if (edit && !usual) {
      await save(null, () => dashboards.change(id, { period: next }, locale), true);
      setWaiting(false);
      return;
    }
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
    height: (tile, height) => save(tileNow(tile, { height }), () => dashboards.changeTile(id, tile, { height }, locale)),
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
  const add = (tile: NewTile) => {
    save(
      null,
      async () => {
        const now = await dashboards.add(id, tile, locale);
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

  const changeBox = data.can.ask && <ChangeBox key="say" busy={starting} onAsk={ask} onText={setTyping} />;
  // The same dashboard, where its charts and their SQL are edited by hand.
  const inEngineer = !!engineer && data.can.change;
  // What is done to the dashboard as a whole, in one place on every screen.
  const more = (
    <More
      button={moreButton}
      items={[
        // Nobody shows a board on a big screen from a phone every day, and there is little room at the bottom of one.
        narrow && !empty && !edit && { label: t("dash.present"), onPick: present },
        !empty && { label: t("report.print"), onPick: () => window.print() },
        data.can.change &&
          !empty &&
          (data.front
            ? { label: t("dash.off_front"), onPick: () => save((d) => ({ ...d, front: false }), () => dashboards.change(id, { front: false }, locale)) }
            : { label: t("dash.front"), onPick: () => save((d) => ({ ...d, front: true }), () => dashboards.change(id, { front: true }, locale)) }),
        data.can.change &&
          !empty && {
            label: data.front_dates
              ? t("dash.front_dates_on", { when: spanText(locale, data.front_dates[0], new Date(Date.parse(data.front_dates[1]) + 86_400_000).toISOString().slice(0, 10)) })
              : t("dash.front_dates"),
            onPick: () => setDating(true),
          },
        data.can.change && !empty && { label: t("dash.copy"), onPick: copy },
        data.can.change &&
          !empty && { label: t("dash.report"), href: `/simple/reports/new?${new URLSearchParams({ board: id, period: data.period.id })}` },
        inEngineer && { label: t("dash.engineer"), href: dashboardPath(id, { edit: true }) },
        inEngineer &&
          data.own_places && {
            label: t("dash.as_engineer"),
            onPick: () => save(null, () => dashboards.change(id, { as_engineer: true }, locale), true),
          },
        data.can.change && { label: t("dash.delete"), danger: true, onPick: () => setAsking(true) },
      ]}
    />
  );
  const checked = allChecked(data.tiles);
  const tileEditor = (tile: TileData) => dashboardPath(id, { widget: tile.id });
  // Why no figure says how it stands against the period before.
  const begins = data.tiles.some((x) => x.change) ? null : data.tiles.map((x) => x.begins).find(Boolean);
  const status = updating
    ? t(load.total > 1 ? "dash.refreshing_of" : "dash.refreshing", { done: load.done, total: load.total })
    : load.failed.length > 0
      ? data.can.refresh && t("dash.refresh_failed", { sources: load.failed.join(", ") })
      : fresh && t(changed === null ? "dash.refreshed" : changed === 0 ? "dash.refreshed_none" : changed === 1 ? "dash.refreshed_one" : "dash.refreshed_some", { count: changed ?? 0 });
  return (
    <div className="sv-page sv-dash">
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
                save((d) => ({ ...d, title }), () => dashboards.change(id, { title }, locale));
              }}
            />
          </>
        ) : (
          <>
            <Logo />
            <Heading name={data.title} />
          </>
        )}
        <p className="sv-period sv-printonly">{t("print.on", { period: shownFor(data.period), date: dateText(locale, new Date().toLocaleDateString("sv-SE")) })}</p>
        <div className="sv-dash-tools">
          {!empty && <PeriodPicker period={data.period} chosen={waiting && chosen ? chosen : data.period.id} own={eachItsOwn} onPick={pick} />}
          {data.can.share && !empty && !edit && (
            <ShowSomebody as="link" kind="dashboard" about={id} title={data.title} say={setNote} />
          )}
          {more}
        </div>
        {!empty && !edit && !waiting && !eachItsOwn && <OwnChoice period={data.period} usual={data.usual_period} mine={data.own_periods && !!chosenPeriod(id)} onPick={pick} onBack={() => pick(null)} />}
        {edit && (
          <p className="sv-small">
            {t("dash.name_hint")} {!empty && t("period.for_all")}
          </p>
        )}
        {dating && (
          <FrontDates
            dates={data.front_dates ?? null}
            close={() => setDating(false)}
            save={(dates) => {
              setDating(false);
              save(null, () => dashboards.change(id, { front_dates: dates }, locale), true);
            }}
          />
        )}
        {edit && !empty && (
          <Disclosure label={t("theme.look")}>
            <ThemePanel theme={data.theme ?? null} change={dress} />
          </Disclosure>
        )}
      </div>
      {empty && <p className="sv-lead">{t(edit ? "dash.empty" : "dash.empty_reader")}</p>}
      <div className="sv-wide" aria-busy={waiting} data-waiting={waiting ? "" : undefined}>
        {edit && changeBox}
        <div className={`sv-board${hasBackground(data.theme) ? " sv-themed" : ""}`} style={themed(data.theme)}>
          <TileGrid tiles={data.tiles} colours={data.own_colours} edits={edit ? edits : null} links quiet editor={inEngineer ? tileEditor : null}>
            {edit && <AddTile list={list} on={data.tiles.flatMap((x) => x.answer ?? [])} add={add} id={id} />}
          </TileGrid>
        </div>
        {checked && <p className="sv-front-checked sv-small">{checked}</p>}
        {!edit && !empty && (
          <div className="sv-noprint sv-moved">
            <Moved answers={[...new Set(data.tiles.flatMap((x) => x.answer ?? []))]} updates={updates} onFound={setChanged} />
          </div>
        )}
        {begins && <p className="sv-small">{t("front.begins", { month: named(locale, begins, "month") })}</p>}
        <Samples names={data.samples} />
        {!edit && <OneName names={data.names} />}
        {!edit && changeBox}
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
          note={note ?? undefined}
          left={
            edit ? (
              <span aria-hidden>{said}</span>
            ) : (
              <>
                {data.can.refresh && load.jobs > 0 && !updating && (
                  <button type="button" className="sv-textlink" onClick={refresh}>
                    {t("answer.refresh")}
                  </button>
                )}
                <span role="status">{status}</span>
              </>
            )
          }
        >
          {edit && !!data.steps?.undo && (
            <Button key="undo" onClick={() => back("undo")}>
              {t("tile.undo")}
            </Button>
          )}
          {edit && !!data.steps?.redo && (
            <Button key="redo" onClick={() => back("redo")}>
              {t("dash.redo")}
            </Button>
          )}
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
          {!edit && !empty && !narrow && (
            <Button key="present" kind={typing ? "secondary" : "primary"} onClick={present}>
              {t("dash.present")}
            </Button>
          )}
        </ActionBar>
      )}
    </div>
  );
}
