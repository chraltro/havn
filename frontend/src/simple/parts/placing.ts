import { useEffect, useRef, useState, type PointerEvent, type RefObject } from "react";
import { flowPlaces, type Place } from "../../dashboardFlow";
import { GAP, GRID_COLS, MIN_H, MIN_W, ROW_HEIGHT, placed } from "../../gridLayout";
import type { Tile } from "../dashboards";
import { madeSize } from "../dashboards";
import type { Arrangement } from "./lift";

/* Where the tiles of a page stand in the grid of 24 columns that both views share, and how one is dragged in it. */

export type Places = Record<string, Place>;

/** Narrower than this, tiles stand under each other in reading order. simple.css has the same number. */
export const STACKED = "(max-width: 1000px)";

const PITCH = ROW_HEIGHT + GAP;
const EDGE = 80;

/** The places as the screen has them: the ones somebody decided, or for a page nobody has arranged, where each tile is seen now. */
export function placesNow(list: HTMLElement | null, tiles: Tile[], arranged: boolean): Places {
  if (arranged && tiles.every((x) => x.place)) return Object.fromEntries(tiles.map((x) => [x.id, x.place!]));
  const cells = tiles.map((x) => list?.querySelector<HTMLElement>(`[data-tile="${CSS.escape(x.id)}"]`));
  const wide = list?.clientWidth ?? 0;
  if (!wide || cells.some((c) => !c?.offsetWidth)) {
    const flow = flowPlaces(tiles.map(madeSize), tiles.map((x) => x.place?.h ?? 5), window.innerWidth);
    return Object.fromEntries(tiles.map((x, i) => [x.id, flow[i]]));
  }
  const gap = parseFloat(getComputedStyle(list!).columnGap) || 0;
  const column = (wide + gap) / GRID_COLS;
  const out: Places = {};
  let [top, y, high] = [cells[0]!.offsetTop, 1, 0];
  tiles.forEach((x, i) => {
    const el = cells[i]!;
    if (el.offsetTop > top + 1) [top, y, high] = [el.offsetTop, y + high, 0];
    const h = Math.max(MIN_H, Math.ceil((el.offsetHeight + GAP) / PITCH));
    high = Math.max(high, h);
    const left = Math.round((el.offsetLeft - list!.offsetLeft) / column) + 1;
    out[x.id] = { x: Math.max(1, Math.min(GRID_COLS, left)), y, w: Math.max(1, Math.round((el.offsetWidth + gap) / column)), h };
  });
  return out;
}

export interface Gesture {
  id: string;
  x: number;
  y: number;
  from: Place;
  /** Where everything stood when it began, and where it would stand now. */
  was: Places;
  now: Places;
}

const asWidgets = (tiles: Tile[], places: Places) => tiles.map((x) => ({ id: x.id, position: places[x.id], config: { locked: x.locked } }));

/** `places` with one tile put at `to`: what lies in the way moves, as in the engineer view and on the server. */
export function withPlaced(tiles: Tile[], places: Places, id: string, to: Place): Places {
  return { ...places, ...Object.fromEntries(placed(asWidgets(tiles, places), id, to).map((p: { id: string; position: Place }) => [p.id, p.position])) };
}

/** Dragging the corner of a tile to another size, with the page as it would be on the screen meanwhile. Moving it is in lift.ts. */
export function useResizing(
  list: RefObject<HTMLElement | null>,
  tiles: Tile[],
  arranged: boolean,
  done: (id: string, to: Place, was: Places, now: Places) => void,
) {
  const [gesture, setGesture] = useState<Gesture | null>(null);
  const live = useRef<Gesture | null>(null);
  live.current = gesture;
  useEffect(() => {
    if (!gesture) return;
    const stop = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setGesture(null);
    };
    document.addEventListener("keydown", stop, true);
    return () => document.removeEventListener("keydown", stop, true);
  }, [!!gesture]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = (e: PointerEvent<HTMLElement>, id: string) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const was = placesNow(list.current, tiles, arranged);
    setGesture({ id, x: e.clientX, y: e.clientY + window.scrollY, from: was[id], was, now: was });
  };
  const go = (e: PointerEvent<HTMLElement>) => {
    const g = live.current;
    if (!g) return;
    if (e.clientY < EDGE) window.scrollBy(0, -14);
    else if (e.clientY > window.innerHeight - EDGE - 60) window.scrollBy(0, 14);
    const column = ((list.current?.clientWidth ?? 0) + GAP) / GRID_COLS;
    if (column <= GAP) return;
    const cols = Math.round((e.clientX - g.x) / column);
    const rows = Math.round((e.clientY + window.scrollY - g.y) / PITCH);
    const { from } = g;
    const to = { ...from, w: Math.max(MIN_W, Math.min(GRID_COLS - from.x + 1, from.w + cols)), h: Math.max(MIN_H, from.h + rows) };
    setGesture({ ...g, now: withPlaced(tiles, g.was, g.id, to) });
  };
  const end = () => {
    const g = live.current;
    if (!g) return;
    setGesture(null);
    const to = g.now[g.id];
    if (to.w !== g.from.w || to.h !== g.from.h) done(g.id, to, g.was, g.now);
  };
  return { gesture, start, go, end, stop: () => setGesture(null) };
}

export const stylesAt = ({ x, y, w, h }: Place) => ({ "grid-column": `${x} / span ${w}`, "grid-row": `${y} / span ${h}` });

/** How far from a line, in columns or rows, a tile still falls into it. */
const NEAR = 1.5;

/** The line nearest to `at` that the other tiles stand in, or the nearest cell when it is not near any. */
function inLine(at: number, lines: number[], last = Infinity) {
  const near = lines.filter((l) => l >= 1 && l <= last && Math.abs(l - at) <= NEAR).sort((a, b) => Math.abs(a - at) - Math.abs(b - at));
  return near[0] ?? Math.max(1, Math.min(last, Math.round(at)));
}

interface Moving {
  was: Places;
  now: Places;
  at: Place;
}

/** Tiles in the grid of 24 columns: the one that is moved goes to the cell it is held over, and what is there makes room. */
export function byPlace(tiles: Tile[], arranged: boolean, done: (id: string, to: Place, was: Places, now: Places) => unknown): Arrangement<Moving | Places> {
  const inside = (m: Moving | Places) => ("was" in m && "now" in m ? (m as Moving) : null);
  return {
    className: "sv-placed",
    start: (list) => placesNow(list, tiles, arranged),
    next(now, id, { dx, dy, width }) {
      const m = inside(now) ?? { was: now as Places, now: now as Places, at: (now as Places)[id] };
      const column = (width + GAP) / GRID_COLS;
      if (column <= GAP) return now;
      const from = m.was[id];
      const others = Object.values(m.was);
      const last = GRID_COLS - from.w + 1;
      const at = {
        ...from,
        x: inLine(from.x + dx / column, [1, last, ...others.flatMap((p) => [p.x, p.x + p.w, p.x + p.w - from.w])], last),
        y: inLine(from.y + dy / PITCH, others.flatMap((p) => [p.y, p.y + p.h])),
      };
      if (at.x === m.at.x && at.y === m.at.y) return now;
      return { was: m.was, at, now: withPlaced(tiles, m.was, id, at) };
    },
    styles(now) {
      return Object.fromEntries(Object.entries(inside(now)?.now ?? (now as Places)).map(([id, p]) => [id, stylesAt(p)]));
    },
    done(id, now) {
      const m = inside(now);
      const to = m?.now[id];
      if (m && to && (to.x !== m.was[id].x || to.y !== m.was[id].y)) return done(id, to, m.was, m.now);
    },
  };
}
