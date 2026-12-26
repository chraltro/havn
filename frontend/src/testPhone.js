import { act } from "@testing-library/react";
import { vi } from "vitest";
import { PHONE_QUERY } from "./usePhone";

/** Gives jsdom a window of phone width. `resize(false)` makes it wide again.
 *  Undo with vi.unstubAllGlobals(). */
export function stubPhone(matches = true) {
  const listeners = new Set();
  const mq = {
    matches,
    media: PHONE_QUERY,
    addEventListener: (_, fn) => listeners.add(fn),
    removeEventListener: (_, fn) => listeners.delete(fn),
  };
  vi.stubGlobal("matchMedia", (query) => (query === PHONE_QUERY ? mq : { matches: false, addEventListener() {}, removeEventListener() {} }));
  return {
    resize(phone) {
      mq.matches = phone;
      act(() => listeners.forEach((fn) => fn()));
    },
  };
}
