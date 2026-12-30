import { useEffect, useRef } from "react";
import type { Steps } from "../../api";
import { dashboards } from "../dashboards";
import type { Locale } from "../types";

export const LOOK_AGAIN_MS = 10_000;

/** Whether somebody is in the middle of a text on this page. */
export const writing = () => !!document.activeElement?.matches("textarea, input:not([type=checkbox]):not([type=radio]), select");

/** Calls `on` when somebody else has changed the dashboard since `seen`. Asks while the page is looked at. */
export function useOthers(id: string, seen: number | undefined, locale: Locale, on: (steps: Steps) => unknown) {
  const latest = useRef(on);
  latest.current = on;
  useEffect(() => {
    if (seen === undefined) return;
    let left = false;
    const ask = async () => {
      if (document.visibilityState !== "visible") return;
      const now = await dashboards.steps(id, seen, locale).catch(() => null);
      if (!left && now?.others) latest.current(now);
    };
    const timer = setInterval(ask, LOOK_AGAIN_MS);
    document.addEventListener("visibilitychange", ask);
    return () => {
      left = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", ask);
    };
  }, [id, seen, locale]);
}
