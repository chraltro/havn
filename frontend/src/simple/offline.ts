import { useSyncExternalStore } from "react";

/* Since when the numbers on the page are, while the network is gone. Null when it is not. */
let since: number | null = null;
const listeners = new Set<() => void>();

export function oldNumbers(at: number | null) {
  if (at === since) return;
  since = at;
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => void listeners.delete(l);
};

export const useOldNumbers = () => useSyncExternalStore(subscribe, () => since);
