import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { isMine } from "../mine";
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

/**
 * The sessions to clear away when something new is started. One this tab began is dropped at once.
 * One it did not begin may be open in another tab, so the server drops it only when nobody was at it lately.
 */
export const toClear = (open: Home["open_sessions"], mine: (id: string) => boolean = isMine) =>
  open.filter(isUnused).map((s) => ({ id: s.id, idle: !mine(s.id) }));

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
      await Promise.all(toClear(home?.open_sessions ?? []).map((s) => simple.cancelUnused(s.id, s.idle).catch(() => null)));
      await open(kind, locale, known);
    } catch (e) {
      setProblem((e as Error).message);
      setStarting(false);
    }
  };
  return { start, starting, problem };
}
