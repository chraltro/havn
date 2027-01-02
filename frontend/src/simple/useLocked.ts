import { useEffect } from "react";

/** What lies over a page, and can be scrolled while the page under it stands still. */
const OVER = ".hb-over, .hb-grown, .sv-shade";

/** What a finger that moves this way would scroll, from where it is put and out to what lies over the page. */
function scrolls(from: Element | null, dx: number, dy: number): boolean {
  const aside = Math.abs(dx) > Math.abs(dy);
  for (let el = from; el; el = el.parentElement) {
    const style = getComputedStyle(el);
    const may = /auto|scroll/.test(aside ? style.overflowX : style.overflowY);
    if (may && (aside ? el.scrollWidth > el.clientWidth : el.scrollHeight > el.clientHeight)) return true;
    if (el.matches(OVER)) return false;
  }
  return false;
}

let locks = 0;
let from: { x: number; y: number } | null = null;
const down = (e: TouchEvent) => void (from = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null);
/** The phone scrolls the page under a sheet that has nothing to scroll itself, whatever its CSS says. */
const still = (e: TouchEvent) => {
  if (!from || e.touches.length !== 1 || !e.cancelable) return;
  const el = e.target as Element;
  if (el.closest?.("input[type='range'], [data-moves]")) return;
  if (!scrolls(el, e.touches[0].clientX - from.x, e.touches[0].clientY - from.y)) e.preventDefault();
};

/** The page under a sheet stands still for as long as the sheet is there. */
export function useLocked() {
  useEffect(() => {
    if (!locks++) {
      document.documentElement.classList.add("sv-locked");
      document.addEventListener("touchstart", down, { passive: true });
      document.addEventListener("touchmove", still, { passive: false });
    }
    return () => {
      if (--locks) return;
      document.documentElement.classList.remove("sv-locked");
      document.removeEventListener("touchstart", down);
      document.removeEventListener("touchmove", still);
    };
  }, []);
}
