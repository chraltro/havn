import { useCallback, useEffect, useRef, useState } from "react";
import { StatusError } from "./api";
import type { ReportText } from "./types";

export const SAVE_AFTER_MS = 600;
export const RETRY_AFTER_MS = 3000;

type Look = NonNullable<ReportText["choices"]>;
type Section = NonNullable<Look["sections"]>[string];

const joinLook = (a: Look, b: Look): Look => {
  const sections: Record<string, Section> = { ...a.sections };
  for (const [slug, s] of Object.entries(b.sections ?? {})) {
    const was = sections[slug];
    sections[slug] = { ...was, ...s, ...(was?.notes || s.notes ? { notes: { ...was?.notes, ...s.notes } } : {}) };
  }
  return { ...a, ...b, sections };
};
const join = (a: ReportText, b: ReportText): ReportText => ({
  ...a,
  ...b,
  ...(a.comments || b.comments ? { comments: { ...a.comments, ...b.comments } } : {}),
  ...(a.choices && b.choices ? { choices: joinLook(a.choices, b.choices) } : {}),
});
const empty = (t: ReportText) => t.summary === undefined && !t.comments && !t.choices;

/**
 * Saves words as they are typed. One request at a time, so an older one never
 * lands on top of a newer; what is typed meanwhile goes in the next. What did
 * not arrive stays here and is sent again until it does.
 */
export function useSaving(send: (text: ReportText) => Promise<unknown>) {
  const [trouble, setTrouble] = useState<"unsaved" | "refused" | null>(null);
  const waiting = useRef<ReportText>({});
  const running = useRef<Promise<boolean> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const sender = useRef(send);
  sender.current = send;

  /** Send what is waiting. True when nothing is left unsaved. */
  const flush = useCallback((): Promise<boolean> => {
    clearTimeout(timer.current);
    if (running.current) return running.current.then(() => flush());
    if (empty(waiting.current)) return Promise.resolve(true);
    const text = waiting.current;
    waiting.current = {};
    const run = sender.current(text).then(
      () => {
        setTrouble(null);
        return true;
      },
      (e) => {
        // The report was prepared or deleted elsewhere; sending again cannot help.
        const refused = e instanceof StatusError && [400, 403, 404, 409].includes(e.status);
        setTrouble(refused ? "refused" : "unsaved");
        if (!refused) {
          waiting.current = join(text, waiting.current);
          timer.current = setTimeout(flush, RETRY_AFTER_MS);
        }
        return false;
      },
    );
    running.current = run.finally(() => {
      running.current = null;
    });
    return running.current;
  }, []);

  const change = useCallback(
    (text: ReportText) => {
      waiting.current = join(waiting.current, text);
      clearTimeout(timer.current);
      timer.current = setTimeout(flush, SAVE_AFTER_MS);
    },
    [flush],
  );

  useEffect(() => {
    const leave = (e: BeforeUnloadEvent) => {
      if (empty(waiting.current) && !running.current) return;
      flush();
      e.preventDefault();
    };
    window.addEventListener("beforeunload", leave);
    return () => {
      window.removeEventListener("beforeunload", leave);
      flush();
    };
  }, [flush]);

  return { change, flush, trouble };
}
