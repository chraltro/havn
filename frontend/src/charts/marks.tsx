import { createContext, useCallback, useContext, useRef, type PointerEvent, type ReactNode } from "react";
import { ChartActions, type Action } from "./Card";
import type { Stop } from "./Frame";
import type { Cell } from "./types";

/** What a page offers for a mark: the column it is of, as the query names it, its value there, and what it is called. */
export type MarkActions = (column: string, value: Cell, name: string) => Action[];

export const MarkContext = createContext<MarkActions | null>(null);

/** Puts what the page offers on the card of each mark in the chart inside, whose marks are values of `column`. */
export function Marked({ column, children }: { column?: string | null; children: ReactNode }) {
  const marks = useContext(MarkContext);
  const outer = useContext(ChartActions);
  const act = useCallback(
    (stop: Stop) => [...(marks && column && stop.raw !== undefined ? marks(column, stop.raw, stop.head) : []), ...(outer?.(stop) ?? [])],
    [marks, outer, column],
  );
  if (!marks || !column) return <>{children}</>;
  return (
    <MarkContext.Provider value={null}>
      <ChartActions.Provider value={act}>{children}</ChartActions.Provider>
    </MarkContext.Provider>
  );
}

/** How long a finger is held on a mark before its card comes up, and how far it may slip meanwhile. */
const HELD_MS = 500;
const SLIP = 10;

/** A finger that is held still. `held` is true for the click that comes when it is lifted, which then does nothing. */
export function useHeld(open: () => void) {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const from = useRef({ x: 0, y: 0 });
  const done = useRef(false);
  const stop = () => clearTimeout(timer.current);
  return {
    down: (e: PointerEvent) => {
      stop();
      done.current = false;
      if (e.pointerType !== "touch") return;
      from.current = { x: e.clientX, y: e.clientY };
      timer.current = setTimeout(() => {
        // The tile it stands in has been lifted by the same finger.
        if (document.documentElement.dataset.lifting !== undefined) return;
        done.current = true;
        open();
      }, HELD_MS);
    },
    /** Whether the finger has left the place it was put down at. */
    move: (e: PointerEvent): boolean => {
      const away = Math.hypot(e.clientX - from.current.x, e.clientY - from.current.y) > SLIP;
      if (away) stop();
      return away;
    },
    stop,
    held: () => {
      const was = done.current;
      done.current = false;
      return was;
    },
  };
}

/** The keys that open a menu. */
export const isMenuKey = (e: { key: string; shiftKey: boolean }) => e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey);
