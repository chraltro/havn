import { useEffect, useRef, useState, type PointerEvent, type RefObject } from "react";
import { flowPlaces, type Place } from "../../dashboardFlow";
import { GAP, GRID_COLS, MIN_H, MIN_W, ROW_HEIGHT, placed } from "../../gridLayout";
import type { Tile } from "../dashboards";
import { madeSize } from "../dashboards";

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
  kind: "move" | "resize";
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

/** Dragging a tile to another place, or its corner to another size, with the page as it would be on the screen meanwhile. */
export function usePlacing(
  list: RefObject<HTMLElement | null>,
  tiles: Tile[],
  arranged: boolean,
  done: (kind: Gesture["kind"], id: string, to: Place, was: Places, now: Places) => void,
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
  const start = (kind: Gesture["kind"], e: PointerEvent<HTMLElement>, id: string) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const was = placesNow(list.current, tiles, arranged);
    setGesture({ kind, id, x: e.clientX, y: e.clientY + window.scrollY, from: was[id], was, now: was });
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
    const within = (n: number, low: number, high: number) => Math.max(low, Math.min(high, n));
    const { from } = g;
    const to =
      g.kind === "move"
        ? { ...from, x: within(from.x + cols, 1, GRID_COLS - from.w + 1), y: Math.max(1, from.y + rows) }
        : { ...from, w: within(from.w + cols, MIN_W, GRID_COLS - from.x + 1), h: Math.max(MIN_H, from.h + rows) };
    setGesture({ ...g, now: withPlaced(tiles, g.was, g.id, to) });
  };
  const end = () => {
    const g = live.current;
    if (!g) return;
    setGesture(null);
    const to = g.now[g.id];
    if (["x", "y", "w", "h"].some((k) => to[k as keyof Place] !== g.from[k as keyof Place])) done(g.kind, g.id, to, g.was, g.now);
  };
  return { gesture, start, go, end, stop: () => setGesture(null) };
}
