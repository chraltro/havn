import { useState, useEffect, useRef } from "react";
import { api } from "../api";
import { afterLook } from "../runCard";
import { whileSeen } from "../whileSeen";

const LOOK_AGAIN = 60_000;

/** The outcome of the last run and the number of open errors, for the header and the nav rail. */
export function useRunStatus({ running, runSummary, setRunSummary }) {
  // Run status indicator (header)
  const [recentStatus, setRecentStatus] = useState(null); // "success" | "failed" | null
  // Error-level items in Home's attention queue, shown as the Observe badge.
  const [attentionCount, setAttentionCount] = useState(0);
  // How many sources, models and exports a run of everything starts.
  const [steps, setSteps] = useState(null);
  const prevRunningRef = useRef(false);
  useEffect(() => {
    if (prevRunningRef.current && !running) {
      // Running just went from true to false — determine status from runSummary
      // Only show status if we actually have a summary; skip if null (avoids
      // showing "Failed" when the summary hasn't been set yet)
      if (runSummary) {
        setRecentStatus(runSummary.status === "success" ? "success" : "failed");
        const timer = setTimeout(() => setRecentStatus(null), 10000);
        prevRunningRef.current = running;
        return () => clearTimeout(timer);
      }
    }
    prevRunningRef.current = running;
  }, [running, runSummary]);

  // Keep the Observe badge current off the Home page too: on load, after every
  // run, and once a minute for what a job or somebody else put right.
  // HomePanel reports the same count whenever it loads.
  useEffect(() => {
    if (running) return;
    let cancelled = false;
    const look = () => api.getHome()
      .then((d) => {
        if (cancelled) return;
        setAttentionCount((d.attention || []).filter((a) => a.severity === "error").length);
        setSteps(d.steps || null);
        setRunSummary?.((shown) => afterLook(shown, d.failing));
      })
      .catch(() => {});
    look();
    const stop = whileSeen(look, LOOK_AGAIN);
    return () => { cancelled = true; stop(); };
  }, [running, setRunSummary]);

  return { recentStatus, attentionCount, setAttentionCount, steps };
}
