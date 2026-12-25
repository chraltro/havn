import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

/**
 * The size to draw at: the element's own, with `print` for its width while the
 * page is printed. A drawing scaled to the paper would have its text scaled too.
 */
export function useSize<T extends HTMLElement = HTMLElement>(print?: number) {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 720, height: 0 });
  const [printing, setPrinting] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const { clientWidth: width, clientHeight: height } = el;
      if (width) setSize((was) => (was.width === width && was.height === height ? was : { width, height }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (!print) return;
    // The browser takes its picture of the page as soon as these return.
    const before = () => flushSync(() => setPrinting(true));
    const after = () => setPrinting(false);
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
    };
  }, [print]);
  return [ref, printing && print ? print : size.width, size.height] as const;
}
