import { createContext, useCallback, useContext, useState } from "react";
import { flushSync } from "react-dom";
import { usePrinting } from "./usePrinting";
import { PaperContext } from "../print/onPaper";

const measures = new Map<Element, () => void>();
let watch: ResizeObserver | undefined;

/** Another size on paper than a drawing would have by itself, for all that is drawn inside. */
export const PrintedSize = createContext<{ width?: number; height?: number }>({});

/**
 * One observer for every drawing, so that a window made wider redraws them all in
 * one go, and before it is painted: left to React they would show stretched for a frame.
 */
function follow(el: Element, measure: () => void) {
  if (typeof ResizeObserver === "undefined") return () => {};
  watch ??= new ResizeObserver((entries) => flushSync(() => entries.forEach((e) => measures.get(e.target)?.())));
  measures.set(el, measure);
  watch.observe(el);
  return () => {
    measures.delete(el);
    watch?.unobserve(el);
  };
}

/**
 * The size to draw at: the element's own, with `print` for its width while the
 * page is printed, and whether it is being printed. A drawing scaled to the paper would have its text scaled too.
 */
export function useSize<T extends HTMLElement = HTMLElement>(print?: number) {
  const [size, setSize] = useState({ width: 720, height: 0 });
  const printing = usePrinting();
  // On a sheet that is as wide on the screen as on the paper there is nothing to change.
  const sheet = useContext(PaperContext);
  const paper = useContext(PrintedSize);
  // Run for each element there comes to be: a chart that had nothing to draw has none until it does.
  const ref = useCallback((el: T | null) => {
    if (!el) return;
    const measure = () => {
      const { clientWidth: width, clientHeight: height } = el;
      if (width) setSize((was) => (was.width === width && was.height === height ? was : { width, height }));
    };
    measure();
    return follow(el, measure);
  }, []);
  const onPaper = printing && print && !sheet;
  return [ref, onPaper ? (paper.width ?? print) : size.width, size.height, printing, onPaper ? paper.height : undefined] as const;
}
