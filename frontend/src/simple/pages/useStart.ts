import { useEffect, useRef, useState } from "react";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { keepQuestion, keptQuestion, type KeptQuestion } from "../keptQuestion";
import { isMine } from "../mine";
import { lostNetwork } from "../problems";
import { useRoute } from "../route";
import { start as open, type Begun, type Known } from "../start";
import type { Home } from "../types";

// A session still on its first question, or waiting for a file, holds no work worth coming back to.
const FIRST_STATES: Record<string, string[]> = {
  new_source: ["choose_source", "choose_more", "unsupported", "upload"],
  new_question: ["goal", "follow_up"],
  place_accounts: ["accounts"],
  new_dashboard: ["pick"],
  new_report: ["describe"],
  new_export: ["describe", "change"],
  remove_source: ["confirm"],
  source_tables: ["finding_tables", "choose_tables", "choose_sheets"],
};

export const isUnused = (s: Home["open_sessions"][number]) => !!FIRST_STATES[s.kind]?.includes(s.state);

type Kind = "new_source" | "new_question" | "new_dashboard" | "new_export" | "remove_source" | "source_tables" | "load_source" | "place_accounts";

/**
 * The sessions to clear away when something new is started. One this tab began is dropped at once.
 * One it did not begin may be open in another tab, so the server drops it only when nobody was at it lately.
 */
export const toClear = (open: Home["open_sessions"], mine: (id: string) => boolean = isMine) =>
  open.filter(isUnused).map((s) => ({ id: s.id, idle: !mine(s.id) }));

/** How often a question that waits for the network is tried again. */
export const TRY_EVERY_MS = 5000;

/**
 * Start a session and go to it, clearing away the ones nobody got anywhere with. A question asked without network is
 * kept and sent once when it is back; `waiting` is then the question. `resume` also takes up one kept from before.
 */
export function useStart(home: Home | null, resume = false) {
  const { locale, why } = useCopy();
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<KeptQuestion | null>(() => (resume ? keptQuestion() : null));
  const resumed = useRef(!!waiting);
  const here = useRef(true);
  const busy = useRef(false);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // What outlives the page it was started from is ready again on the next.
  const at = JSON.stringify(useRoute());
  useEffect(() => setStarting(false), [at]);

  const send = async (kind: Kind, known: Known, kept: KeptQuestion | null) => {
    if (busy.current) return;
    busy.current = true;
    const begun: Begun = kept ?? {};
    const keep = () => known.ask && keepQuestion({ ask: known.ask, answer: known.answer, look: known.look, at: kept?.at ?? Date.now(), session: begun.session, step: begun.step });
    try {
      await open(kind, locale, known, begun, keep);
      keepQuestion(null);
      if (here.current) setWaiting(null);
    } catch (e) {
      if (known.ask && !(e instanceof StatusError) && lostNetwork(e)) {
        keep();
        if (here.current) setWaiting(keptQuestion() ?? { ask: known.ask, answer: known.answer, look: known.look, at: Date.now(), ...begun });
      } else {
        keepQuestion(null);
        setWaiting(null);
        setProblem(why(e));
      }
      setStarting(false);
    } finally {
      busy.current = false;
    }
  };

  const start = async (kind: Kind, known: Known = {}) => {
    if (starting || busy.current) return;
    setStarting(true);
    setProblem(null);
    setWaiting(null);
    await Promise.all(toClear(home?.open_sessions ?? []).map((s) => simple.cancelUnused(s.id, s.idle).catch(() => null)));
    await send(kind, known, null);
  };

  const again = useRef<() => void>(() => {});
  again.current = () => {
    if (waiting && document.visibilityState !== "hidden") send("new_question", { ask: waiting.ask, answer: waiting.answer, look: waiting.look }, waiting);
  };
  useEffect(() => {
    if (!waiting) return;
    const now = () => again.current();
    // One kept from another visit is not made to wait for the first turn.
    if (resumed.current) now();
    resumed.current = false;
    const timer = setInterval(now, TRY_EVERY_MS);
    window.addEventListener("online", now);
    document.addEventListener("visibilitychange", now);
    return () => {
      clearInterval(timer);
      window.removeEventListener("online", now);
      document.removeEventListener("visibilitychange", now);
    };
  }, [waiting]);

  /** The question is not to be sent after all. */
  const takeBack = () => {
    keepQuestion(null);
    if (waiting?.session) simple.cancel(waiting.session).catch(() => null);
    setWaiting(null);
  };
  return { start, starting, problem, waiting, takeBack };
}
