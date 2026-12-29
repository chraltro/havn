import { createContext, useContext, useMemo, useRef, type RefObject } from "react";
import { textScale } from "./style";
import type { Cell } from "./types";

/** What the page knows about a chart on it. */
export interface OnPage {
  /** The marks of this chart that somebody has pressed, until they are let go. */
  pressed: Cell[];
  /** Whether anything is chosen on the page. What is left of the names then stands in the order all of them had. */
  picked: boolean;
  order: RefObject<string[] | null>;
}

export const OnPageContext = createContext<OnPage | null>(null);

/** What a page provides around each of its charts. */
export function useOnPage(pressed: Cell[], picked: boolean): OnPage {
  const order = useRef<string[] | null>(null);
  const said = JSON.stringify(pressed);
  return useMemo(() => ({ pressed: JSON.parse(said) as Cell[], picked, order }), [said, picked]);
}

/** The place among `cells` that is pressed, or null, and which of the names there when that is pressed too. */
export function usePressed(): (cells: (Cell | undefined)[]) => [number | null, ((name: string) => boolean)?] {
  const pressed = useContext(OnPageContext)?.pressed;
  return (cells) => {
    if (!pressed?.length) return [null];
    const at = cells.findIndex((c) => c !== undefined && pressed.some((p) => String(p) === String(c)));
    if (at < 0) return [null];
    const others = pressed.map(String).filter((p) => p !== String(cells[at]));
    return [at, others.length ? (name) => others.includes(name) : undefined];
  };
}

/** The places of `names` in the order they had before anything was chosen, the rest last as it was. */
export function useSteadyOrder(names: string[], rest?: string | null): number[] {
  const page = useContext(OnPageContext);
  const said = JSON.stringify(names);
  return useMemo(() => {
    const at = names.map((_, i) => i);
    if (!page) return at;
    if (!page.picked || !page.order.current) {
      if (!page.picked) page.order.current = names;
      return at;
    }
    const before = page.order.current;
    const place = (n: string) => (n === rest ? Infinity : before.indexOf(n) < 0 ? before.length : before.indexOf(n));
    return at.sort((a, b) => place(names[a]) - place(names[b]) || a - b);
  }, [said, rest, page]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** How many times its usual size everything in a chart is, where it has a whole screen to itself. */
export const Enlarged = createContext(1);

/** The size of the text of a chart, by what it was saved with and where it stands. */
export const useScale = (size: unknown): number => textScale(size) * useContext(Enlarged);
