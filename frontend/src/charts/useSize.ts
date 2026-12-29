import { useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { usePrinting } from "./usePrinting";

const measures = new Map<Element, () => void>();
let watch: ResizeObserver | undefined;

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
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 720, height: 0 });
  const printing = usePrinting();
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const { clientWidth: width, clientHeight: height } = el;
      if (width) setSize((was) => (was.width === width && was.height === height ? was : { width, height }));
    };
    measure();
    return follow(el, measure);
  }, []);
  return [ref, printing && print ? print : size.width, size.height, printing] as const;
}
