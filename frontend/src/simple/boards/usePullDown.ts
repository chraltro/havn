import { useEffect, useRef, type RefObject } from "react";
import { EASE, reducedMotion } from "../motion";

/** How far it is pulled before it closes, and how far a finger slips without meaning anything by it. */
const FAR = 90;
const SLIP = 8;

/** Something over the page follows a finger that pulls it down from its top, and closes when it has gone far enough. */
export function usePullDown(roll: RefObject<HTMLElement | null>, moved: RefObject<HTMLElement | null>, close: (by: number) => void) {
  const shut = useRef(close);
  shut.current = close;
  useEffect(() => {
    const el = roll.current;
    if (!el) return;
    let from: { x: number; y: number } | null = null;
    let [taken, by] = [false, 0];
    const at = (y: number) => void (moved.current!.style.transform = y ? `translateY(${y}px)` : "");
    const down = (e: TouchEvent) => {
      [taken, by] = [false, 0];
      const free = e.touches.length === 1 && el.scrollTop <= 0 && !(e.target as HTMLElement).closest("input, select, textarea");
      from = free ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
    };
    const go = (e: TouchEvent) => {
      if (!from) return;
      const [dy, dx] = [e.touches[0].clientY - from.y, Math.abs(e.touches[0].clientX - from.x)];
      if (!taken) {
        if (dy < -SLIP / 2 || dx > SLIP) from = null;
        if (!from || dy <= SLIP || dy <= dx) return;
        taken = true;
      }
      e.preventDefault();
      at((by = Math.max(0, dy - SLIP)));
    };
    const up = () => {
      if (!taken) return;
      taken = false;
      if (by > FAR) return shut.current(by);
      at(0);
      if (!reducedMotion()) moved.current!.animate?.([{ transform: `translateY(${by}px)` }, { transform: "none" }], { duration: 200, easing: EASE });
    };
    el.addEventListener("touchstart", down, { passive: true });
    el.addEventListener("touchmove", go, { passive: false });
    el.addEventListener("touchend", up);
    el.addEventListener("touchcancel", up);
    return () => {
      el.removeEventListener("touchstart", down);
      el.removeEventListener("touchmove", go);
      el.removeEventListener("touchend", up);
      el.removeEventListener("touchcancel", up);
    };
  }, [roll, moved]);
}
