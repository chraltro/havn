import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { navigate } from "../route";
import type { Home } from "../types";
import { seedSession } from "../useWizard";

// A session still on its first question, or waiting for a file, holds no work worth coming back to.
const FIRST_STATES: Record<string, string[]> = {
  new_source: ["choose_source", "upload"],
  new_question: ["goal"],
  remove_source: ["confirm"],
};

export const isUnused = (s: Home["open_sessions"][number]) => !!FIRST_STATES[s.kind]?.includes(s.state);

/** Start a session and go to it, clearing away the ones nobody got anywhere with. */
export function useStart(home: Home | null) {
  const { locale } = useCopy();
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const start = async (kind: "new_source" | "new_question" | "remove_source", source?: string) => {
    if (starting) return;
    setStarting(true);
    setProblem(null);
    try {
      await Promise.all((home?.open_sessions ?? []).filter(isUnused).map((s) => simple.cancelUnused(s.id).catch(() => null)));
      const payload = await simple.create(kind, locale, source);
      seedSession(payload);
      navigate(`/simple/new/${encodeURIComponent(payload.session.id)}`);
    } catch (e) {
      setProblem((e as Error).message);
      setStarting(false);
    }
  };
  return { start, starting, problem };
}
