import { useEffect, useMemo, useState } from "react";
import { flowPlaces, sizeOf } from "./dashboardFlow";
import { at, readingOrder } from "./gridLayout";

/** How wide a widget nobody has placed is: a text needs more than a third to be read. */
const flowSize = (w) => (w.widget_type === "text" && sizeOf(at(w).w) === "small" ? "wide" : sizeOf(at(w).w));

/**
 * The widgets of a dashboard with the places they have on a screen this wide. One that nobody has arranged stands as it
 * does in the simple view: its widgets beside each other as they fit.
 */
export function useStanding(dashboard, pages) {
  const [wide, setWide] = useState(() => window.innerWidth);
  useEffect(() => {
    const follow = () => setWide(window.innerWidth);
    window.addEventListener("resize", follow);
    return () => window.removeEventListener("resize", follow);
  }, []);
  const flowing = dashboard?.arranged === false;
  const all = dashboard?.widgets;
  const names = pages.map((p) => p.id).join("\n");
  return useMemo(() => {
    if (!flowing) return all || [];
    const first = pages[0]?.id;
    const on = (w) => w.config?.page_id || first;
    return [...new Set([first, ...pages.map((p) => p.id)])].flatMap((page) => {
      const here = readingOrder(all.filter((w) => on(w) === page));
      const places = flowPlaces(here.map(flowSize), here.map((w) => at(w).h), wide);
      return here.map((w, i) => ({ ...w, position: places[i] }));
    });
  }, [all, flowing, names, wide]); // eslint-disable-line react-hooks/exhaustive-deps
}
