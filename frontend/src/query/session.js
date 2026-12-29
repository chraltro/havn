const MAX_HISTORY = 50;

// The panel unmounts on every tab switch (App renders it conditionally), so
// anything kept only in component state was lost: switch away mid-run and the
// result vanished even though the query finished. This module-level session
// outlives the component, so coming back restores the last result, the error,
// the view and the LIMIT toggle, and reattaches to a run still in flight.
export const session = {
  results: null,
  error: null,
  asked: null,        // { text, start }: the box as it was, and where in it the statement last sent begins
  viewMode: "table",
  limitEnabled: true,
  runSeq: 0,          // bumps per result, so the table resets its sort/filters/column state
  running: null,      // { promise, controller } while a run is in flight
};


export function getHistory() {
  try {
    return JSON.parse(localStorage.getItem("havn_query_history") || "[]");
  } catch { return []; }
}

/** Newest first, and the same text only once. */
export function withoutRepeats(h) {
  const seen = new Set();
  return h.filter((e) => !seen.has(e.sql) && seen.add(e.sql));
}

export function saveHistory(h) {
  localStorage.setItem("havn_query_history", JSON.stringify(h.slice(0, MAX_HISTORY)));
}

export function getSavedParams() {
  try {
    return JSON.parse(localStorage.getItem("havn_query_params") || "{}");
  } catch { return {}; }
}
