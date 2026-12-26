import { useCallback, useEffect, useRef, useState, type SetStateAction } from "react";
import { StatusError } from "../api";
import { same, seen, takeEarly } from "../seen";

export type Failure = { kind: "missing" | "refused" | "failed"; message: string };

/**
 * Load a page's data, and load it again without taking the old data off the screen.
 *
 * With `keep`, which names what `load` reads right now, the data read under that
 * name before is shown at once and then read again behind it.
 */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], keep?: () => string | null) {
  const naming = useRef(keep);
  naming.current = keep;
  const kept = (): { key: string | null; hit: T | undefined } => {
    const key = naming.current?.() ?? null;
    return { key, hit: key === null ? undefined : seen.get<T>(key) };
  };
  const shown = useRef<string | null>(null);
  const [data, show] = useState<T | null>(() => {
    const { key, hit } = kept();
    shown.current = hit === undefined ? null : key;
    return hit ?? null;
  });
  const [failure, setFailure] = useState<Failure | null>(null);
  const run = useRef(0);
  /** A change made on the page is kept too, so that coming back shows it. */
  const setData = useCallback((next: SetStateAction<T | null>) => {
    show((now) => {
      const value = typeof next === "function" ? (next as (now: T | null) => T | null)(now) : next;
      if (shown.current !== null && value !== null) seen.put(shown.current, value);
      return value;
    });
  }, []);
  const reload = useCallback(async () => {
    const mine = ++run.current;
    const { key, hit } = kept();
    if (key !== shown.current && hit !== undefined) {
      shown.current = key;
      setFailure(null);
      show(hit);
    }
    try {
      const early = key === null ? undefined : takeEarly<T>(key);
      const got = await (early ? early.catch(load) : load());
      if (mine !== run.current) return;
      setFailure(null);
      const before = key !== null && shown.current === key ? seen.get<T>(key) : undefined;
      if (key !== null) seen.put(key, before !== undefined && same(before, got) ? before : got);
      shown.current = key;
      // The same numbers again are not a reason to draw the page again.
      if (before === undefined || !same(before, got)) show(got);
    } catch (e) {
      if (mine !== run.current) return;
      const status = e instanceof StatusError ? e.status : 0;
      setFailure({ kind: status === 404 ? "missing" : status === 403 ? "refused" : "failed", message: (e as Error).message });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    const { key, hit } = kept();
    shown.current = hit === undefined ? null : key;
    show(hit ?? null);
    setFailure(null);
    reload();
    return () => {
      run.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reload]);
  return { data, setData, failure, reload };
}
