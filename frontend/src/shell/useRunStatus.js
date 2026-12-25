import { useState, useEffect, useRef } from "react";
import { api } from "../api";

/** The outcome of the last run and the number of open errors, for the header and the nav rail. */
export function useRunStatus({ running, runSummary }) {
  // Run status indicator (header)
  const [recentStatus, setRecentStatus] = useState(null); // "success" | "failed" | null
  // Error-level items in Home's attention queue, shown as the Observe badge.
  const [attentionCount, setAttentionCount] = useState(0);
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

  // Keep the Observe badge current off the Home page too: on load and after
  // every run. HomePanel reports the same count whenever it loads.
  useEffect(() => {
    if (running) return;
    let cancelled = false;
    api.getHome()
      .then((d) => {
        if (!cancelled) setAttentionCount((d.attention || []).filter((a) => a.severity === "error").length);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [running]);

  return { recentStatus, attentionCount, setAttentionCount };
}
