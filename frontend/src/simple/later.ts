/**
 * What was asked for can be taken back for a minute, and is done after that. It is done at once when the page is closed
 * or left for good, so that nothing asked for is forgotten.
 */
export const UNDO_MS = 60_000;

const waits = new Map<string, { timer: ReturnType<typeof setTimeout>; run: () => void }>();

/** Do it now, if it still waits. */
export function doNow(key: string) {
  const it = waits.get(key);
  if (!it) return;
  clearTimeout(it.timer);
  waits.delete(key);
  it.run();
}

export function doLater(key: string, run: () => void) {
  doNow(key);
  waits.set(key, { timer: setTimeout(() => doNow(key), UNDO_MS), run });
}

/** Let it be. Says whether it was in time. */
export function takeBack(key: string): boolean {
  const it = waits.get(key);
  if (it) clearTimeout(it.timer);
  return waits.delete(key);
}

export const isWaiting = (key: string) => waits.has(key);

window.addEventListener("pagehide", () => [...waits.keys()].forEach(doNow));
