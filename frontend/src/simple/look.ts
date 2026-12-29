import { useSyncExternalStore } from "react";
import { safeGetItem, safeSetItem } from "../safeStorage";
import { applyTheme } from "../ThemeProvider";
import { DEFAULT_FONT_THEME } from "../themes";

/*
 * Light or dark in the simple view. The choice is its own, apart from the
 * engineer view's theme, and without one it is what the device has.
 * public/look.js reads the same before the first paint.
 */
export type Look = "light" | "dark";
export type LookChoice = Look | "device";

export const LOOK_KEY = "havn_simple_theme";

const listeners = new Set<() => void>();
const asked = (query: string) => (typeof window.matchMedia === "function" ? window.matchMedia(query) : null);
const deviceDark = asked("(prefers-color-scheme: dark)");
const contrast = asked("(forced-colors: active)");
const tell = () => listeners.forEach((f) => f());

export function lookChoice(): LookChoice {
  const chosen = safeGetItem(LOOK_KEY);
  return chosen === "dark" || chosen === "light" ? chosen : "device";
}

export function look(): Look {
  const chosen = lookChoice();
  return chosen === "device" ? (deviceDark?.matches ? "dark" : "light") : chosen;
}

export function applyLook(now: Look = look()) {
  applyTheme(now === "dark" ? "havn-dark" : "havn-light", DEFAULT_FONT_THEME);
}

export function chooseLook(next: LookChoice) {
  safeSetItem(LOOK_KEY, next);
  applyLook();
  tell();
}

function useOf<T extends string | boolean>(read: () => T): T {
  return useSyncExternalStore((f) => {
    listeners.add(f);
    return () => listeners.delete(f);
  }, read);
}

export const useLook = () => useOf(look);
export const useLookChoice = () => useOf(lookChoice);
/** The device draws everything in its own few colours, whatever the page asks for. */
export const useHighContrast = () => useOf(() => !!contrast?.matches);

/** Follows the device while the simple view is open, until somebody has chosen. */
export function followDevice(): () => void {
  const changed = () => {
    if (lookChoice() === "device") applyLook();
    tell();
  };
  deviceDark?.addEventListener?.("change", changed);
  contrast?.addEventListener?.("change", tell);
  return () => {
    deviceDark?.removeEventListener?.("change", changed);
    contrast?.removeEventListener?.("change", tell);
  };
}
