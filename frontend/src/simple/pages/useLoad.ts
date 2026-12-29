import { useCallback, useEffect, useRef, useState, type SetStateAction } from "react";
import { StatusError } from "../api";
import { oldNumbers } from "../offline";
import { useAgain } from "../useAgain";
import { peekEarly, same, seen, takeEarly } from "../seen";

export type Failure = { kind: "missing" | "refused" | "failed"; message: string; /** The server answered, and this is what it said. */ told?: boolean };

/**
 * Load a page's data, and load it again without taking the old data off the screen.
 *
 * `name` says what `load` reads right now. The data read under that name before
 * is shown at once and then read again behind it. With `once` nothing is kept:
 * for a page that starts a form from its data, which must not change under it.
 * What was read while the link to the page was being pressed is used either way.
 */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], name?: () => string | null, { once = false } = {}) {
  const naming = useRef(name);
  naming.current = name;
  const known = (): { key: string | null; hit: T | undefined } => {
    const key = naming.current?.() ?? null;
    if (key === null) return { key, hit: undefined };
    const early = peekEarly<T>(key);
    if (once) return { key, hit: early };
    return { key, hit: seen.current(key) ? seen.get<T>(key) : (early ?? seen.get<T>(key)) };
  };
  const keep = (key: string | null, value: T) => {
    if (key !== null && !once) seen.put(key, value);
  };
  const shown = useRef<string | null>(null);
  const [data, show] = useState<T | null>(() => {
    const { key, hit } = known();
    shown.current = hit === undefined ? null : key;
    return hit ?? null;
  });
  const [failure, setFailure] = useState<Failure | null>(null);
  const run = useRef(0);
  const reading = useRef(0);
  /** Let what is being read come to nothing, since it was asked for before a change. Says whether there was anything. */
  const interrupt = useCallback(() => {
    const was = reading.current > 0 && reading.current === run.current;
    run.current += 1;
    return was;
  }, []);
  /** A change made on the page is kept too, so that coming back shows it. */
  const setData = useCallback((next: SetStateAction<T | null>) => {
    show((now) => {
      const value = typeof next === "function" ? (next as (now: T | null) => T | null)(now) : next;
      if (value !== null) keep(shown.current, value);
      return value;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const reload = useCallback(async () => {
    const mine = ++run.current;
    reading.current = mine;
    const { key, hit } = known();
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
      oldNumbers(null);
      const before = key !== null && shown.current === key ? (seen.get<T>(key) ?? hit) : undefined;
      const unchanged = before !== undefined && same(before, got);
      keep(key, unchanged ? before : got);
      shown.current = key;
      // The same numbers again are not a reason to draw the page again.
      if (!unchanged) show(got);
    } catch (e) {
      if (mine !== run.current) return;
      const status = e instanceof StatusError ? e.status : 0;
      if (!(e as { status?: number }).status && key !== null && seen.has(key)) oldNumbers(seen.at(key));
      setFailure({ kind: status === 404 ? "missing" : status === 403 ? "refused" : "failed", message: (e as Error).message, told: !!(e as { status?: number }).status });
    } finally {
      if (reading.current === mine) reading.current = 0;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    const { key, hit } = known();
    shown.current = hit === undefined ? null : key;
    show(hit ?? null);
    setFailure(null);
    reload();
    return () => {
      run.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reload]);
  // Only the network, or a server on its way up: a page that is missing or refused stays so.
  useAgain(failure?.kind === "failed" && !failure.told, reload);
  return { data, setData, failure, reload, interrupt };
}
