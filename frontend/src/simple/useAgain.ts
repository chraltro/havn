import { useEffect, useRef } from "react";

/** How often a page that could not be read tries again by itself. */
export const AGAIN_MS = 5000;

/** Call `run` again while `failing`: at intervals, and at once when the network or the screen comes back. */
export function useAgain(failing: boolean, run: () => void) {
  const latest = useRef(run);
  latest.current = run;
  useEffect(() => {
    if (!failing) return;
    const again = () => document.visibilityState !== "hidden" && latest.current();
    const timer = setInterval(again, AGAIN_MS);
    window.addEventListener("online", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", again);
      document.removeEventListener("visibilitychange", again);
    };
  }, [failing]);
}
