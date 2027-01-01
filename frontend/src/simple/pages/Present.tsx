import { BrandContext } from "../../charts/brand";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { spanText } from "../../charts/format";
import { isSet, say, valueText } from "../../filters/words";
import { COLOR_THEMES } from "../../themes";
import { useCopy } from "../context";
import { chosenPeriod, dashboardKey, dashboards, madeSize, partsSaid, type Dashboard as DashboardData, type Tile as TileData } from "../dashboards";
import Button from "../parts/Button";
import Cross from "../parts/Cross";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import Logo from "../parts/Logo";
import { usePeriodSpan } from "../parts/PeriodPicker";
import { samplesText } from "../parts/Samples";
import Tile, { useAllChecked } from "../parts/Tile";
import { sixths, type Place } from "../../dashboardFlow";
import { navigate } from "../route";
import { themed } from "../themes";
import { useLoad } from "./useLoad";

export const RELOAD_MS = 5 * 60_000;
const ROWS = 2;
const CONTROLS_MS = 2500;
/** How long a page stays when nobody has chosen. */
const USUAL_PACE = 20;
/** Kept in the browser, so that a screen on the wall goes on after a restart. */
const TURNING = "havn_present_turning";
const SECONDS = "havn_present_seconds";
export const PACES = [5, 10, 20, 30, 60];

/** How much larger everything is in a tile that has the screen to itself. */
const ALONE = 1.4;

/** The least height of a chart that can be read from the other end of a room. */
const LEAST = 190;

/** Whether a tile is a number and what is said about it, which takes half the height of one with a chart. */
const isShort = ({ form, made, caveat }: TileData) => !caveat && (made ? made.widget_type === "kpi" : form === "figure");

/**
 * The rows of the dashboard as it was made, as many to a screen as there is height for: `[tile, sixths it takes]`.
 * A row with a tile in `tight` had too little height for what it shows, and gets a screen to itself.
 */
export function screens(tiles: TileData[], tight: ReadonlySet<string> = new Set()): [TileData, number][][][] {
  const widths = sixths(tiles.map(madeSize));
  const rows: [TileData, number][][] = [];
  let left = 0;
  tiles.forEach((tile, i) => {
    if (!left) {
      rows.push([]);
      left = 6;
    }
    rows[rows.length - 1].push([tile, widths[i]]);
    left -= widths[i];
  });
  const out: [TileData, number][][][] = [];
  let room = 0;
  for (const row of rows) {
    const takes = row.some(([x]) => tight.has(x.id)) ? ROWS + SHORT : heightOf(row);
    if (!out.length || takes > room) {
      out.push([]);
      // A row of numbers leaves room for two with charts under it.
      room = ROWS + SHORT;
    }
    out[out.length - 1].push(row);
    room -= takes;
  }
  return out;
}

/** How many rows of the grid a screen holds: a row of numbers, and two of charts under it. */
const HELD = 15;
/** What a row takes that had too little height: the screen, but for a row of numbers over it. */
const TALL = HELD - 4;
/** Fewer rows than this do not fill the screen: a row of numbers stays a row of numbers. */
const FILLS = 7;

export interface Screen {
  /** The name of the page it is from, where the dashboard has several. */
  name?: string;
  rows: number;
  tiles: { tile: TileData; place: Place }[];
}

/**
 * The screens of a dashboard somebody has arranged: each tile where it was put, as much at a time as there is height for.
 * The page is only cut between rows that no tile stands across, so what stands beside each other stays together.
 * A row of nothing but filters is left out, since nobody presses them there: the line under the title says what is chosen.
 */
export function placedScreens(tiles: TileData[], pages: { id: string; name: string }[] = [], tight: ReadonlySet<string> = new Set()): Screen[] {
  const out: Screen[] = [];
  const first = pages[0]?.id;
  for (const page of pages.length ? pages : [{ id: "", name: "" }]) {
    const on = tiles.filter((x) => x.place && (!first || (x.page ?? first) === page.id)).sort((a, b) => a.place!.y - b.place!.y);
    const bands: { top: number; end: number; tiles: TileData[] }[] = [];
    for (const tile of on) {
      const { y, h } = tile.place!;
      const last = bands[bands.length - 1];
      if (last && y < last.end) {
        last.tiles.push(tile);
        last.end = Math.max(last.end, y + h);
      } else bands.push({ top: y, end: y + h, tiles: [tile] });
    }
    let open: Screen | null = null;
    let taken = 0;
    for (const band of bands) {
      if (band.tiles.every((x) => x.filter)) continue;
      const rows = band.end - band.top;
      const takes = band.tiles.some((x) => tight.has(x.id)) ? Math.max(rows, band.tiles.every(isShort) ? HELD - TALL : TALL) : rows;
      if (!open || taken + takes > HELD) {
        out.push((open = { ...(pages.length > 1 ? { name: page.name } : {}), rows: 0, tiles: [] }));
        taken = 0;
      }
      taken += takes;
      const from: number = open.rows + 1 - band.top;
      open.tiles.push(...band.tiles.map((tile) => ({ tile, place: { ...tile.place!, y: tile.place!.y + from } })));
      open.rows += rows;
    }
  }
  return out;
}

const SHORT = 0.5;
const heightOf = (row: [TileData, number][]) => (row.every(([x]) => isShort(x)) ? SHORT : 1);

/** The size of one design pixel: the page is drawn for 1080 lines and scales with the screen. */
function useUnit() {
  const read = () => (window.innerWidth < 900 ? 0 : Math.max(0.5, Math.min(window.innerHeight / 1080, window.innerWidth / 1920)));
  const [unit, setUnit] = useState(read);
  useEffect(() => {
    const measure = () => setUnit(read());
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, []);
  return unit;
}

/** Keep the screen from going dark while someone is showing it, where the browser can. */
function useAwake() {
  useEffect(() => {
    let lock: { release: () => Promise<void> } | null = null;
    let stopped = false;
    const ask = () => {
      if (document.visibilityState !== "visible") return;
      (navigator as any).wakeLock?.request("screen").then(
        (got: typeof lock) => (stopped ? got?.release() : (lock = got)),
        () => {},
      );
    };
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => {
      stopped = true;
      document.removeEventListener("visibilitychange", ask);
      lock?.release().catch(() => {});
    };
  }, []);
}

const isDark = () => getComputedStyle(document.documentElement).colorScheme.includes("dark");

/** A dashboard for a projector or a screen on the wall: the tiles, larger, and only the way out in sight. */
export default function Present({ id }: { id: string }) {
  const { locale, t } = useCopy();
  const shownFor = usePeriodSpan();
  const allChecked = useAllChecked();
  const { data, failure, reload } = useLoad<DashboardData>(
    () => dashboards.get(id, chosenPeriod(id), locale),
    [id, locale],
    () => dashboardKey(id, chosenPeriod(id), locale),
  );
  const [at, setAt] = useState(0);
  // Null follows the theme the reader has.
  const [dark, setDark] = useState<boolean | null>(null);
  const [near, setNear] = useState(false);
  const unit = useUnit();
  useAwake();

  const leave = useCallback(() => {
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    navigate(`/simple/d/${encodeURIComponent(id)}`, { replace: true });
  }, [id]);

  useEffect(() => {
    const timer = setInterval(reload, RELOAD_MS);
    return () => clearInterval(timer);
  }, [reload]);

  const [tight, setTight] = useState<ReadonlySet<string>>(new Set());
  const needsMore = useCallback((tile: string) => setTight((now) => (now.has(tile) ? now : new Set(now).add(tile))), []);
  // Another size of the screen has another height.
  useEffect(() => setTight(new Set()), [unit]);
  // On a phone the tiles stand under each other as on the page itself.
  const list = unit === 0;
  const placed = useMemo(() => (data?.arranged && !list ? placedScreens(data.tiles, data.pages, tight) : null), [data, list, tight]);
  const pages = useMemo(() => screens(data?.tiles ?? [], tight), [data, tight]);
  const last = Math.max(0, (placed ?? pages).length - 1);
  const shown = Math.min(at, last);
  const go = useCallback((by: number) => setAt((now) => Math.max(0, Math.min(last, Math.min(now, last) + by))), [last]);
  const [turning, setTurning] = useState(() => localStorage.getItem(TURNING) === "1");
  const turn = () => {
    localStorage.setItem(TURNING, turning ? "0" : "1");
    setTurning(!turning);
  };
  const [pace, setPace] = useState(() => Number(localStorage.getItem(SECONDS)) || USUAL_PACE);
  const paced = (seconds: number) => {
    localStorage.setItem(SECONDS, String(seconds));
    setPace(seconds);
  };
  useEffect(() => {
    if (!turning || !last || unit === 0) return;
    const timer = setTimeout(() => setAt(shown === last ? 0 : shown + 1), pace * 1000);
    return () => clearTimeout(timer);
  }, [turning, shown, last, unit, pace]);
  const flip = useCallback(() => setDark((now) => !(now ?? isDark())), []);

  // The browser takes Escape for itself while the page fills the screen.
  const full = useRef(false);
  useEffect(() => {
    const change = () => {
      if (full.current && !document.fullscreenElement) leave();
      full.current = !!document.fullscreenElement;
    };
    change();
    document.addEventListener("fullscreenchange", change);
    return () => document.removeEventListener("fullscreenchange", change);
  }, [leave]);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") leave();
      else if (e.key.toLowerCase() === "d") flip();
      else if (["ArrowRight", "ArrowDown", "PageDown"].includes(e.key) || (e.key === " " && e.target === document.body)) go(1);
      else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(e.key)) go(-1);
      else return;
      e.preventDefault();
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, [flip, go, leave]);

  const page = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!unit || !page.current) return;
    for (const cell of page.current.querySelectorAll<HTMLElement>("[data-tile]")) {
      const chart = cell.querySelector<HTMLElement>(".sv-tile-body > .hv-chart:not(.hv-bars)");
      if (chart?.offsetHeight && chart.offsetHeight < LEAST * unit) needsMore(cell.dataset.tile!);
    }
  });

  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const stir = () => {
    setNear(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setNear(false), CONTROLS_MS);
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const { period } = data;
  const own = !!data.usual_period && period.id !== data.usual_period;
  const checked = [allChecked(data.tiles), samplesText(t, data.samples)].filter((s): s is string => !!s).map((s, i, all) => (all.length > 1 && !/[.:!?]$/.test(s) ? `${s}.` : s)).join(" ");
  const seen = new Set(placed?.flatMap((s) => s.tiles.map((x) => x.tile.id)));
  const chosen = placed ? data.tiles.flatMap(({ id, title, filter }) => (!filter || seen.has(id) || !(filter.unseen || isSet(filter.value)) ? [] : [`${title}: ${filter.unseen ? say(locale, "hidden") : valueText(locale, filter.value)}`])) : [];
  const span = period.start && period.end ? spanText(locale, period.start, period.end) : null;
  const colours = dark === null ? undefined : COLOR_THEMES[dark ? "havn-dark" : "havn-light"].vars;
  // Light or dark chosen here is stronger than the look of the board.
  const style = { ...(dark === null ? themed(data.theme) : colours), ...(dark === null ? {} : { colorScheme: dark ? "dark" : "light" }), "--u": `${unit || 0.72}px` } as Record<string, unknown> as CSSProperties;
  return (
    <BrandContext.Provider value={data.theme?.base ?? null}>
    <div className={`sv sv-present${list ? " sv-present-list" : ""}${near ? "" : " sv-present-still"}`} style={style} onPointerMove={stir} onPointerDown={stir}>
      <header>
        <Logo dark={dark ?? undefined} />
        <Heading name={data.title} />
        {placed?.[shown]?.name && <p>{placed[shown].name}</p>}
        <p>{[own ? `${shownFor(period)}. ${t("period.yours")}` : shownFor(period), ...(data.said ?? []), ...partsSaid(data.tiles), ...chosen].join(" · ")}</p>
        <button type="button" className="sv-close sv-present-end" aria-label={t("present.end")} title={t("present.end")} onClick={leave}>
          <Cross />
        </button>
      </header>
      {placed?.slice(shown, shown + 1).map(({ tiles, rows }) => {
        const size = unit * (tiles.length === 1 ? ALONE : 1);
        return (
          <div key={shown} ref={page} className="sv-present-screen sv-present-placed" style={{ gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`, maxHeight: rows < FILLS ? `${(rows * 100) / FILLS}%` : undefined, "--u": `${size}px` } as CSSProperties}>
            {tiles.map(({ tile, place }) => (
              <div key={tile.id} data-tile={tile.id} className={place.h * 2 <= HELD ? "sv-present-half" : undefined} style={{ gridColumn: `${place.x} / span ${place.w}`, gridRow: `${place.y} / span ${place.h}` }}>
                <Tile tile={tile} large={size} said={span} quiet cramped={needsMore} />
              </div>
            ))}
          </div>
        );
      })}
      {!placed && (list ? pages : pages.slice(shown, shown + 1)).map((rows, n) => {
        const size = unit * (rows.flat().length === 1 ? ALONE : 1);
        const screen = list ? undefined : { gridTemplateRows: rows.map((r) => `minmax(0, ${heightOf(r)}fr)`).join(" "), "--u": `${size}px` };
        return (
          <div key={list ? n : shown} ref={list ? undefined : page} className={`sv-present-screen${!list && rows.length > 1 ? " sv-present-half" : ""}`} style={screen as CSSProperties}>
            {rows.flat().map(([tile, columns]) => (
              <div key={tile.id} data-tile={tile.id} style={{ gridColumn: list ? undefined : `span ${columns}` }}>
                <Tile tile={tile} large={size} said={span} quiet cramped={list ? undefined : needsMore} />
              </div>
            ))}
          </div>
        );
      })}
      {!pages.length && <p className="sv-lead">{t("dash.empty_reader")}</p>}
      <footer>
        <span className="sv-present-controls">
          {!list && last > 0 && (
            <>
              <Button small disabled={shown === 0} aria-label={t("present.back")} onClick={() => go(-1)}>
                ←
              </Button>
              <Button small disabled={shown === last} aria-label={t("present.next")} onClick={() => go(1)}>
                →
              </Button>
              <Button small onClick={turn}>
                {t(turning ? "present.stay" : "present.turn")}
              </Button>
              {turning && (
                <select className="sv-btn sv-btn-row" aria-label={t("present.pace")} value={pace} onChange={(e) => paced(Number(e.target.value))}>
                  {PACES.map((n) => (
                    <option key={n} value={n}>
                      {t("present.seconds", { count: n })}
                    </option>
                  ))}
                </select>
              )}
            </>
          )}
          <Button small onClick={flip}>
            {t((dark ?? isDark()) ? "present.light" : "present.dark")}
          </Button>
        </span>
        {checked && <span className="sv-present-checked">{checked}</span>}
        {!list && last > 0 && (
          <span role="status">
            {shown + 1} / {last + 1}
          </span>
        )}
      </footer>
    </div>
    </BrandContext.Provider>
  );
}
