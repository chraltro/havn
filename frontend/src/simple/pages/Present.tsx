import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { spanText } from "../../charts/format";
import { COLOR_THEMES } from "../../themes";
import { useCopy } from "../context";
import { chosenPeriod, dashboardKey, dashboards, type Dashboard as DashboardData, type Tile as TileData } from "../dashboards";
import Button from "../parts/Button";
import Cross from "../parts/Cross";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import Logo from "../parts/Logo";
import { usePeriodSpan } from "../parts/PeriodPicker";
import { samplesText } from "../parts/Samples";
import Tile, { useAllChecked } from "../parts/Tile";
import { madeSize, sixths } from "../parts/TileGrid";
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
  const pages = useMemo(() => screens(data?.tiles ?? [], tight), [data, tight]);
  const last = Math.max(0, pages.length - 1);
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
  const checked = [allChecked(data.tiles), samplesText(t, data.samples)].filter(Boolean).join(" ");
  const span = period.start && period.end ? spanText(locale, period.start, period.end) : null;
  const colours = dark === null ? undefined : COLOR_THEMES[dark ? "havn-dark" : "havn-light"].vars;
  // On a phone the tiles stand under each other as on the page itself.
  const list = unit === 0;
  // Light or dark chosen here is stronger than the look of the board.
  const style = { ...(dark === null ? themed(data.theme) : colours), ...(dark === null ? {} : { colorScheme: dark ? "dark" : "light" }), "--u": `${unit || 0.72}px` } as Record<string, unknown> as CSSProperties;
  return (
    <div className={`sv sv-present${list ? " sv-present-list" : ""}${near ? "" : " sv-present-still"}`} style={style} onPointerMove={stir} onPointerDown={stir}>
      <header>
        <Logo dark={dark ?? undefined} />
        <Heading name={data.title} />
        <p>{own ? `${shownFor(period)}. ${t("period.yours")}` : shownFor(period)}</p>
        <button type="button" className="sv-close sv-present-end" aria-label={t("present.end")} title={t("present.end")} onClick={leave}>
          <Cross />
        </button>
      </header>
      {(list ? pages : pages.slice(shown, shown + 1)).map((rows, n) => {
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
  );
}
