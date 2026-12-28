import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { spanText } from "../../charts/format";
import { COLOR_THEMES } from "../../themes";
import { useCopy } from "../context";
import { chosenPeriod, dashboardKey, dashboards, type Dashboard as DashboardData, type Tile as TileData } from "../dashboards";
import Button from "../parts/Button";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import { usePeriodName } from "../parts/PeriodPicker";
import Tile from "../parts/Tile";
import { spans } from "../parts/TileGrid";
import { navigate } from "../route";
import { useLoad } from "./useLoad";

export const RELOAD_MS = 5 * 60_000;
const ROWS = 2;
const CONTROLS_MS = 2500;
export const TURN_MS = 20_000;
/** Kept in the browser, so that a screen on the wall goes on after a restart. */
const TURNING = "havn_present_turning";

/** How much larger everything is in a tile that has the screen to itself. */
const ALONE = 1.4;

/** Names that fit under their figure in a third of the screen, and names that fit beside a pie there. */
const FEW_NAMES = 3;
const FEW_SLICES = 6;
const PIES = ["pie", "donut"];
/** Whether a drawn chart holds several numbers: bars side by side, one chart over the other, or more names over time than one line holds. */
const several = (picture: TileData["picture"], made: TileData["made"]) =>
  picture ? (picture.series.length > (picture.grain ? FEW_NAMES : 1) && !["pie", "bars"].includes(picture.form)) || picture.series.some((s) => s.panel > 0) : made?.widget_type === "chart" && made.columns.length > 2 && !PIES.includes(made.chart_type ?? "");

/** Whether a third of the screen is too little: a paragraph, a chart with a note above it, many names, or several numbers. */
const needsWidth = ({ form, chart_type, image, caveat, picture, made, bars, source, result }: TileData) =>
  (form === "text" && !image) ||
  (form === "bars" && (picture?.rows ?? bars ?? []).length > FEW_NAMES) ||
  (!!caveat && !!(picture || made?.widget_type === "chart")) ||
  (PIES.includes(made?.chart_type ?? chart_type ?? form) && (made?.rows ?? picture?.rows ?? []).length > FEW_SLICES) ||
  several(picture, made) ||
  // A name to each colour takes a third column.
  (source === "sql" && form === "chart" && (result?.columns.length ?? 0) > 2 && !PIES.includes(chart_type ?? ""));

/** Rows of three columns, two to a screen: `[tile, columns it takes]`. */
export function screens(tiles: TileData[]): [TileData, number][][][] {
  const widths = spans(tiles.map((x) => (needsWidth(x) ? "wide" : x.size)), 3);
  const rows: [TileData, number][][] = [];
  let left = 0;
  tiles.forEach((tile, i) => {
    if (!left) {
      rows.push([]);
      left = 3;
    }
    rows[rows.length - 1].push([tile, widths[i]]);
    left -= widths[i];
  });
  const out = [];
  for (let i = 0; i < rows.length; i += ROWS) out.push(rows.slice(i, i + ROWS));
  return out;
}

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

/** A dashboard for a projector or a screen on the wall: the tiles, larger, and nothing to press in sight. */
export default function Present({ id }: { id: string }) {
  const { locale, t } = useCopy();
  const periodName = usePeriodName();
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

  const pages = useMemo(() => screens(data?.tiles ?? []), [data]);
  const last = Math.max(0, pages.length - 1);
  const shown = Math.min(at, last);
  const go = useCallback((by: number) => setAt((now) => Math.max(0, Math.min(last, Math.min(now, last) + by))), [last]);
  const [turning, setTurning] = useState(() => localStorage.getItem(TURNING) === "1");
  const turn = () => {
    localStorage.setItem(TURNING, turning ? "0" : "1");
    setTurning(!turning);
  };
  useEffect(() => {
    if (!turning || !last || unit === 0) return;
    const timer = setTimeout(() => setAt(shown === last ? 0 : shown + 1), TURN_MS);
    return () => clearTimeout(timer);
  }, [turning, shown, last, unit]);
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

  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const stir = () => {
    setNear(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setNear(false), CONTROLS_MS);
  };
  useEffect(() => () => clearTimeout(timer.current), []);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const { period } = data;
  const named = periodName(period.id);
  const span = period.start && period.end ? spanText(locale, period.start, period.end) : null;
  const colours = dark === null ? undefined : COLOR_THEMES[dark ? "havn-dark" : "havn-light"].vars;
  // On a phone the tiles stand under each other as on the page itself.
  const list = unit === 0;
  const style = { ...colours, ...(dark === null ? {} : { colorScheme: dark ? "dark" : "light" }), "--u": `${unit || 0.72}px` } as CSSProperties;
  return (
    <div className={`sv sv-present${list ? " sv-present-list" : ""}${near ? "" : " sv-present-still"}`} style={style} onPointerMove={stir} onPointerDown={stir}>
      <header>
        <Heading name={data.title} />
        <p>{[named, span].filter((x, i, all) => x && all.indexOf(x) === i).join(", ")}</p>
      </header>
      {(list ? pages : pages.slice(shown, shown + 1)).map((rows, n) => {
        const size = unit * (rows.flat().length === 1 ? ALONE : 1);
        const screen = list ? undefined : { gridTemplateRows: `repeat(${rows.length}, minmax(0, 1fr))`, "--u": `${size}px` };
        return (
          <div key={list ? n : shown} className="sv-present-screen" style={screen as CSSProperties}>
            {rows.flat().map(([tile, columns]) => (
              <div key={tile.id} data-tile={tile.id} data-wide={!list && columns > 1 ? "" : undefined} style={{ gridColumn: list ? undefined : `span ${columns}` }}>
                <Tile tile={tile} large={size} said={span} />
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
            </>
          )}
          <Button small onClick={flip}>
            {t((dark ?? isDark()) ? "present.light" : "present.dark")}
          </Button>
          <Button small onClick={leave}>
            {t("present.end")}
          </Button>
        </span>
        {!list && last > 0 && (
          <span role="status">
            {shown + 1} / {last + 1}
          </span>
        )}
      </footer>
    </div>
  );
}
