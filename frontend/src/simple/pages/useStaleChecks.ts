import { useEffect, useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Tile } from "../dashboards";

/** An answer built since its last check shows a number nothing vouches for yet, so it is checked again. */
export function useStaleChecks(tiles: Tile[] | undefined, reload: () => Promise<void>) {
  const { locale } = useCopy();
  const done = useRef(new Set<string>());
  const [checking, setChecking] = useState(false);
  useEffect(() => {
    const due = [
      ...new Set(
        (tiles ?? [])
          .filter((x) => x.answer && x.trust?.stale && !x.trust.refresh.running && x.problem !== "deleted")
          // A new build is a new reason to check.
          .map((x) => `${x.answer}\n${x.trust!.built_at ?? x.trust!.updated_at}`),
      ),
    ].filter((key) => !done.current.has(key));
    if (!due.length) return;
    due.forEach((key) => done.current.add(key));
    setChecking(true);
    (async () => {
      for (const key of due) await simple.check(key.split("\n")[0], locale).catch(() => null);
      await reload();
      setChecking(false);
    })();
  }, [tiles, reload, locale]);
  return checking;
}
