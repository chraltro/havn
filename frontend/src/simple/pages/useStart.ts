import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { start as open, type Known } from "../start";
import type { Home } from "../types";

// A session still on its first question, or waiting for a file, holds no work worth coming back to.
const FIRST_STATES: Record<string, string[]> = {
  new_source: ["choose_source", "choose_more", "unsupported", "upload"],
  new_question: ["goal", "follow_up"],
  new_dashboard: ["pick"],
  new_report: ["describe"],
  new_export: ["describe", "change"],
  remove_source: ["confirm"],
  source_tables: ["choose_tables", "choose_sheets"],
};

export const isUnused = (s: Home["open_sessions"][number]) => !!FIRST_STATES[s.kind]?.includes(s.state);

type Kind = "new_source" | "new_question" | "new_dashboard" | "new_export" | "remove_source" | "source_tables" | "load_source";

/** Start a session and go to it, clearing away the ones nobody got anywhere with. */
export function useStart(home: Home | null) {
  const { locale } = useCopy();
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const start = async (kind: Kind, known: Known = {}) => {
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
