import { createContext, useSyncExternalStore } from "react";
import { safeGetItem, safeSetItem } from "../../safeStorage";

/*
 * Two ways the simple view can look: the dashboards side by side with the question and the menu at hand (this folder),
 * and the one from before. Each person can change between them in the menu.
 *
 * To put the one from before back for everybody, set this to false.
 */
export const BOARDS = true;

const KEY = "havn_simple_shape";
const listeners = new Set<() => void>();

const chosen = (): boolean => {
  const own = safeGetItem(KEY);
  return own === "boards" ? true : own === "before" ? false : BOARDS;
};

export function chooseBoards(on: boolean) {
  safeSetItem(KEY, on ? "boards" : "before");
  listeners.forEach((f) => f());
}

export const useBoardsChosen = (): boolean =>
  useSyncExternalStore((f) => {
    listeners.add(f);
    return () => listeners.delete(f);
  }, chosen);

/** Whether the page lets somebody choose between the two at all. */
export const OfferedContext = createContext(false);

const ASKS = "havn_simple_asks";
/** Whether this person could ask the last time, so that the button stands there from the start. */
export const askedLast = (): boolean => safeGetItem(ASKS) === "1";
export const rememberAsks = (may: boolean) => safeSetItem(ASKS, may ? "1" : "");
