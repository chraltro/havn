import { useEffect, useRef } from "react";

const open: { close: () => void }[] = [];
/** Steps back that this file takes itself, after something was closed by a press. */
let own = 0;
const depth = () => (window.history.state?.sheet as number | undefined) ?? 0;

window.addEventListener("popstate", () => {
  if (own) own -= 1;
  else open.pop()?.close();
});

/** The phone's Back closes what came up over a page, or was opened on it, before it leaves the page. The last one first. */
export function useBackCloses(on: boolean, close: () => void) {
  const now = useRef(close);
  now.current = close;
  useEffect(() => {
    if (!on) return;
    const it = { close: () => now.current() };
    open.push(it);
    if (depth() < open.length) window.history.pushState({ ...window.history.state, sheet: open.length }, "");
    return () => {
      const at = open.indexOf(it);
      if (at < 0) return;
      open.splice(at, 1);
      // Another page may be on its way, and it has a place of its own in the history.
      setTimeout(() => {
        if (depth() <= open.length) return;
        own += 1;
        window.history.back();
      }, 0);
    };
  }, [on]);
}
