import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { start as open, type Known } from "../start";
import type { Home } from "../types";

// A session still on its first question, or waiting for a file, holds no work worth coming back to.
const FIRST_STATES: Record<string, string[]> = {
  new_source: ["choose_source", "upload"],
  new_question: ["goal"],
  new_dashboard: ["pick"],
  remove_source: ["confirm"],
};

export const isUnused = (s: Home["open_sessions"][number]) => !!FIRST_STATES[s.kind]?.includes(s.state);

/** Start a session and go to it, clearing away the ones nobody got anywhere with. */
export function useStart(home: Home | null) {
  const { locale } = useCopy();
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const start = async (kind: "new_source" | "new_question" | "new_dashboard" | "remove_source", known: Known = {}) => {
    if (starting) return;
    setStarting(true);
    setProblem(null);
    try {
      await Promise.all((home?.open_sessions ?? []).filter(isUnused).map((s) => simple.cancelUnused(s.id).catch(() => null)));
      await open(kind, locale, known);
    } catch (e) {
      setProblem((e as Error).message);
      setStarting(false);
    }
  };
  return { start, starting, problem };
}
