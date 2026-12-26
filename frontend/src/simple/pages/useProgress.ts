import { useEffect, useRef } from "react";

export const POLL_MS = 2000;

/**
 * Follows an update of the numbers while it runs, and loads the page again when
 * it has ended. Only the progress is asked for on the way: the numbers take
 * seconds to read while the sources are being loaded. One question at a time, so
 * a slow answer is not overtaken by the next.
 */
export function useProgress<P extends { running: boolean }>(
  running: boolean,
  progress: () => Promise<P>,
  reload: () => Promise<void>,
  onProgress?: (now: P) => void,
) {
  const latest = useRef({ progress, onProgress });
  latest.current = { progress, onProgress };
  useEffect(() => {
    if (!running) return;
    let timer: ReturnType<typeof setTimeout>;
    let left = false;
    const ask = async () => {
      const now = await latest.current.progress().catch(() => null);
      if (left) return;
      if (now?.running) latest.current.onProgress?.(now);
      else if (now) await reload();
      // Goes on after the last one too: when the numbers could not be loaded, `running` still holds.
      if (!left) timer = setTimeout(ask, POLL_MS);
    };
    timer = setTimeout(ask, POLL_MS);
    return () => {
      left = true;
      clearTimeout(timer);
    };
  }, [running, reload]);
}
