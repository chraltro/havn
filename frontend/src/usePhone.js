import { useSyncExternalStore } from "react";

/** The width under which the engineer view is laid out for one column: a phone,
 *  or a tablet held upright. The
 *  media queries in shell/phone.css and NavRail.jsx use the same number. */
export const PHONE_QUERY = "(max-width: 900px)";

const query = () => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia(PHONE_QUERY) : null);

function subscribe(onChange) {
  const mq = query();
  mq?.addEventListener?.("change", onChange);
  return () => mq?.removeEventListener?.("change", onChange);
}

/** Whether the window is phone width now. Follows rotation and resizing. */
export default function usePhone() {
  return useSyncExternalStore(subscribe, () => !!query()?.matches, () => false);
}
