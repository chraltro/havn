import { useEffect, useRef, useState } from "react";
import { safeGetItem, safeSetItem } from "../safeStorage";
import { useCopy } from "./context";
import type { Payload } from "./types";

/*
 * The browser says that something is ready when the work has taken a while and
 * the page is not the one being looked at. It is asked for once, after a long
 * wait. The message comes from the open page itself: nothing is sent by mail or
 * through anybody else, and it holds no figures.
 */
export const TELL_KEY = "havn_simple_tell";
/** From here on a wait is long enough to ask, and to do something else in. */
export const LONG_WAIT_MS = 20_000;

const possible = () => window.isSecureContext && "Notification" in window;

async function say(title: string, body: string, url: string) {
  try {
    const shown = new Notification(title, { body, tag: url });
    shown.onclick = () => {
      window.focus();
      shown.close();
    };
  } catch {
    // On Android only a worker may.
    const worker = await navigator.serviceWorker?.register("/notify.js").then(() => navigator.serviceWorker.ready);
    await worker?.showNotification(title, { body, tag: url, data: url });
  }
}

export interface Tell {
  yes: () => void;
  no: () => void;
}

/** The question to put to somebody who waits, or null when there is none. */
export function useTellWhenReady(view: Payload | null): Tell | null {
  const { t } = useCopy();
  const pending = !!view?.step.pending;
  const began = useRef<number | null>(null);
  const [long, setLong] = useState(false);
  const [asked, setAsked] = useState(() => safeGetItem(TELL_KEY) !== null);

  useEffect(() => {
    if (!pending) return;
    began.current = Date.now();
    const timer = setTimeout(() => setLong(true), LONG_WAIT_MS);
    return () => {
      clearTimeout(timer);
      setLong(false);
    };
  }, [pending]);

  const title = view?.step.title ?? "";
  useEffect(() => {
    if (pending || began.current === null) return;
    const waited = Date.now() - began.current;
    began.current = null;
    if (waited < LONG_WAIT_MS || !document.hidden || !possible() || Notification.permission !== "granted" || safeGetItem(TELL_KEY) !== "yes") return;
    void say(t("tell.ready"), title, window.location.href).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending]);

  if (!long || asked || !possible() || Notification.permission === "denied") return null;
  const answer = (said: "yes" | "no") => {
    safeSetItem(TELL_KEY, said);
    setAsked(true);
  };
  return {
    yes: () => void Promise.resolve(Notification.requestPermission()).then((p) => answer(p === "granted" ? "yes" : "no")),
    no: () => answer("no"),
  };
}
