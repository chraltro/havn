import { useEffect, useRef } from "react";
import { simple } from "./api";
import type { NotLoaded } from "./types";

export const LOOK_EVERY_MS = 2500;

/** Loads yesterday when the page is opened before it is there, and tells when it has come. `began` is called when it is on its way. */
export function useYesterday(late: NotLoaded | null | undefined, began: () => void, done: () => void) {
  const asked = useRef(false);
  const calls = useRef({ began, done });
  calls.current = { began, done };
  const starts = !!late?.starts && !late.loading;
  useEffect(() => {
    if (!starts || asked.current) return;
    asked.current = true;
    // Refused while something else runs: the line about the day stands, with the press that loads it.
    simple.loadYesterday().then((got) => got.loading && calls.current.began(), () => {});
  }, [starts]);
  const loading = !!late?.loading;
  useEffect(() => {
    if (!loading) return;
    let gone = false;
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      const got = await simple.yesterday().catch(() => null);
      if (gone) return;
      if (got && !got.loading) return calls.current.done();
      timer = setTimeout(look, LOOK_EVERY_MS);
    };
    timer = setTimeout(look, LOOK_EVERY_MS);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [loading]);
}
