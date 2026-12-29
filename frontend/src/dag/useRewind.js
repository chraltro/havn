import { useState, useEffect, useMemo } from "react";
import { api } from "../api";

// Stable empty-object identity for snapshot lookups that miss (avoids redraw churn).
const EMPTY = {};

/** Runs and table snapshots for rewind mode, and the one the slider points at. */
export function useRewind({ rewindMode, before }) {
  // Rewind state
  const [runs, setRuns] = useState([]);
  const [snapshots, setSnapshots] = useState([]);
  const [sliderIndex, setSliderIndex] = useState(-1);
  const [rewindError, setRewindError] = useState(null);
  const [rewindReload, setRewindReload] = useState(0);

  // Load rewind data when entering rewind mode
  useEffect(() => {
    if (!rewindMode) return;
    let cancelled = false;
    setRewindError(null);
    Promise.all([
      api.getRewindRuns(),
      api.getRewindSnapshots(),
    ]).then(([r, s]) => {
      if (cancelled) return;
      setRuns(r);
      setSnapshots(s);
      // Newest first. Asked for the way back from a run, it is the last good one before it.
      const good = before ? r.findIndex((run) => run.status === "success" && new Date(run.started_at).getTime() < before) : -1;
      if (r.length > 0) setSliderIndex(Math.max(good, 0));
    }).catch((e) => {
      if (!cancelled) setRewindError(e.message || "Request failed");
    });
    return () => { cancelled = true; };
  }, [rewindMode, rewindReload, before]);

  // Index snapshots by run_id -> model_name
  const snapshotsByRun = useMemo(() => {
    const map = {};
    for (const s of snapshots) {
      if (!map[s.run_id]) map[s.run_id] = {};
      map[s.run_id][s.model_name] = s;
    }
    return map;
  }, [snapshots]);

  // Previous run snapshots (for delta calculation)
  const currentRunId = runs[sliderIndex]?.run_id;
  const prevRunId = runs[sliderIndex + 1]?.run_id;

  // Use a shared EMPTY constant on a miss so these keep a stable identity
  // across renders — otherwise a fresh {} each render churns the `draw`
  // useCallback (and the ResizeObserver effect) on every state change.
  const currentSnaps = snapshotsByRun[currentRunId] || EMPTY;
  const prevSnaps = snapshotsByRun[prevRunId] || EMPTY;

  return {
    runs, setRuns, setSnapshots, sliderIndex, setSliderIndex, rewindError, setRewindReload,
    snapshotsByRun, currentSnaps, prevSnaps,
  };
}
