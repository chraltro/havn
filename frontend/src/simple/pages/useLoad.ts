import { useCallback, useEffect, useRef, useState } from "react";
import { StatusError } from "../api";

export type Failure = { kind: "missing" | "refused" | "failed"; message: string };

/** Load a page's data, and load it again without taking the old data off the screen. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const run = useRef(0);
  const reload = useCallback(async () => {
    const mine = ++run.current;
    try {
      const got = await load();
      if (mine !== run.current) return;
      setFailure(null);
      setData(got);
    } catch (e) {
      if (mine !== run.current) return;
      const status = e instanceof StatusError ? e.status : 0;
      setFailure({ kind: status === 404 ? "missing" : status === 403 ? "refused" : "failed", message: (e as Error).message });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    setData(null);
    setFailure(null);
    reload();
    return () => {
      run.current += 1;
    };
  }, [reload]);
  return { data, setData, failure, reload };
}
