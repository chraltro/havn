import { useSyncExternalStore } from "react";
import { safeGetItem, safeSetItem } from "../safeStorage";
import { applyTheme } from "../ThemeProvider";
import { DEFAULT_FONT_THEME } from "../themes";

/*
 * Light or dark in the simple view. The choice is its own, apart from the
 * engineer view's theme. public/look.js reads the same key before the first paint.
 */
export type Look = "light" | "dark";

export const LOOK_KEY = "havn_simple_theme";

const listeners = new Set<() => void>();

export const look = (): Look => (safeGetItem(LOOK_KEY) === "dark" ? "dark" : "light");

export function applyLook(now: Look = look()) {
  applyTheme(now === "dark" ? "havn-dark" : "havn-light", DEFAULT_FONT_THEME);
}

export function chooseLook(next: Look) {
  safeSetItem(LOOK_KEY, next);
  applyLook(next);
  listeners.forEach((f) => f());
}

export function useLook(): Look {
  return useSyncExternalStore((f) => {
    listeners.add(f);
    return () => listeners.delete(f);
  }, look);
}
