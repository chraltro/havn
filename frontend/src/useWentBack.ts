import { useEffect, useState } from "react";
import { api, type WentBack } from "./api";

const READ_KEY = "havn_went_back_read";
const EVERY_MS = 60_000;
/** Said by the page that put a backup back, so that it does not wait a minute to tell. */
export const WENT_BACK_EVENT = "havn:went-back";

function read(): string | null {
  try {
    return localStorage.getItem(READ_KEY);
  } catch {
    return null;
  }
}

/** The last time somebody went back to a backup, until this person has put the word away. */
export function useWentBack(): [WentBack | null, () => void] {
  const [last, setLast] = useState<WentBack | null>(null);
  useEffect(() => {
    let stopped = false;
    const look = () => {
      if (document.hidden) return;
      api.getWentBack().then((w) => { if (!stopped) setLast(w?.at && w.at !== read() ? w : null); }, () => {});
    };
    look();
    const t = setInterval(look, EVERY_MS);
    document.addEventListener("visibilitychange", look);
    window.addEventListener(WENT_BACK_EVENT, look);
    return () => {
      stopped = true;
      clearInterval(t);
      document.removeEventListener("visibilitychange", look);
      window.removeEventListener(WENT_BACK_EVENT, look);
    };
  }, []);
  const putAway = () => {
    try {
      localStorage.setItem(READ_KEY, last?.at ?? "");
    } catch {
      // It is said again at the next visit.
    }
    setLast(null);
  };
  return [last, putAway];
}
