import { useEffect, useState } from "react";

let last = false;
if (typeof document !== "undefined") {
  document.addEventListener("keydown", () => void (last = true), true);
  document.addEventListener("pointerdown", () => void (last = false), true);
}

/**
 * Whether what came up was called for with the keyboard, or has been used with it since. The browser draws a ring round
 * the button that gets the cursor either way, and after a press that ring says nothing.
 */
export function useKeys(): boolean {
  const [keys, setKeys] = useState(last);
  useEffect(() => {
    const on = () => setKeys(true);
    document.addEventListener("keydown", on, true);
    return () => document.removeEventListener("keydown", on, true);
  }, []);
  return keys;
}
