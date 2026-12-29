/*
 * When the card about a failed run is shown again. It is news once: not after
 * it was put away, and not when what failed works again, whoever built it.
 */
const PUT_AWAY = "havn_runs_put_away";

function putAwayRuns() {
  try { return JSON.parse(localStorage.getItem(PUT_AWAY)) || []; } catch { return []; }
}

/** Remembered in the browser, so that it lasts beyond the session. */
export function putAway(summary) {
  if (!summary?.key) return;
  try { localStorage.setItem(PUT_AWAY, JSON.stringify([...putAwayRuns().filter((k) => k !== summary.key), summary.key].slice(-20))); } catch { /* storage unavailable */ }
}

export const isPutAway = (summary) => !!summary?.key && putAwayRuns().includes(summary.key);

/** The names in `summary` that are among `failing`, what the server says fails now. */
export const stillFailing = (summary, failing) => (summary?.failures || []).map((f) => f.name).filter((n) => n && (failing || []).includes(n));

/**
 * `summary` after a look at what fails now. A failure that was seen there and is
 * gone was put right: null. A name the server does not list is left alone, since
 * then its absence says nothing.
 */
export function afterLook(summary, failing) {
  if (!summary || summary.status !== "failed" || !failing) return summary;
  const now = stillFailing(summary, failing);
  if (now.length) return summary.seen ? summary : { ...summary, seen: true };
  return summary.seen ? null : summary;
}
