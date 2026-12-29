import { useEffect, useRef } from "react";

/** How far a finger moves before it means something. */
const SLACK = 12;

/**
 * Says `data-away` on the element while somebody reads downwards, so that the
 * top line and the bar can slide out of the way. They are back on the way up,
 * at the end of the page, and when the keyboard is in them.
 */
export function useAway<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    let last = window.scrollY;
    const back = () => {
      ref.current?.removeAttribute("data-away");
      last = window.scrollY;
    };
    const scrolled = () => {
      const el = ref.current;
      const now = window.scrollY;
      if (!el || Math.abs(now - last) < SLACK) return;
      const end = document.documentElement.scrollHeight - window.innerHeight - now < 80;
      const held = el.querySelector(":scope > :is(.sv-top, .sv-bar) :focus-visible, :scope > .sv-top [aria-expanded=true]");
      if (now > last && now > 80 && !end && !held) el.setAttribute("data-away", "");
      else el.removeAttribute("data-away");
      last = now;
    };
    window.addEventListener("scroll", scrolled, { passive: true });
    window.addEventListener("resize", back);
    document.addEventListener("focusin", back);
    return () => {
      window.removeEventListener("scroll", scrolled);
      window.removeEventListener("resize", back);
      document.removeEventListener("focusin", back);
    };
  }, []);
  return ref;
}
