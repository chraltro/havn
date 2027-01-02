/**
 * An iPhone places what stands on the lower edge by a height of its own, and can keep an old one: after a step back,
 * after the keyboard has closed, and when the browser's own bars come or go. The bar then hangs in the middle of the
 * page until something moves it. What is missing down to the edge that is seen is measured, and the bar goes there.
 */
const BARS = ".hb-foot, .sv > .sv-bar";
/** The phone is done with its own movement at different times. */
const AFTER_MS = [60, 400, 900, 1800, 3000];
/** While the bar is moved, the phone may put its own height right without saying so. */
const AGAIN_MS = 400;
/** Less than this is a rounding. */
const LEAST = 3;

let drop = 0;

const touch = () => !!window.matchMedia?.("(pointer: coarse)").matches;
const writing = () => !!document.activeElement?.matches("input, textarea, select, [contenteditable]");

const lowest = () => Math.max(...[...document.querySelectorAll(BARS)].map((bar) => bar.getBoundingClientRect()).filter((r) => r.height > 0).map((r) => r.bottom));

/** How far the lowest bar is above the edge of what is seen, were it not moved; 0 when that cannot be said. */
export function missing(): number {
  const seen = window.visualViewport;
  const bottom = lowest();
  // Somebody writes, or has made the page larger: what is seen is then not the whole screen.
  if (!seen || !Number.isFinite(bottom) || writing() || document.documentElement.clientWidth > seen.width + 2) return 0;
  const gap = seen.offsetTop + seen.height - (bottom - drop);
  return gap > LEAST ? Math.round(gap) : 0;
}

export function barInPlace() {
  const next = missing();
  if (next === drop) return;
  drop = next;
  const style = document.documentElement.style;
  if (drop) style.setProperty("--edge-drop", `${drop}px`);
  else style.removeProperty("--edge-drop");
  style.setProperty("--edge-moved", String(drop));
  // Beside the number of the build, while there is one: a picture of the screen then says what the phone did.
  document.querySelector(".hv-build")?.toggleAttribute("data-moved", drop > 0);
}

/** Started once, for every page there is. */
export function keepBarInPlace(): () => void {
  if (!touch()) return () => {};
  let timers: ReturnType<typeof setTimeout>[] = [];
  let again: ReturnType<typeof setInterval> | undefined;
  const look = () => {
    barInPlace();
    clearInterval(again);
    again = drop ? setInterval(() => (barInPlace(), drop || clearInterval(again)), AGAIN_MS) : undefined;
  };
  const soon = () => {
    timers.forEach(clearTimeout);
    timers = AFTER_MS.map((ms) => setTimeout(look, ms));
  };
  const screen = window.visualViewport;
  const on: [EventTarget | null, string][] = [
    [window, "pageshow"],
    [window, "popstate"],
    [window, "resize"],
    [window, "touchend"],
    [document, "focusin"],
    [document, "focusout"],
    [document, "visibilitychange"],
    [screen, "resize"],
  ];
  on.forEach(([at, type]) => at?.addEventListener(type, soon, { passive: true }));
  return () => {
    timers.forEach(clearTimeout);
    clearInterval(again);
    on.forEach(([at, type]) => at?.removeEventListener(type, soon));
    drop = 0;
    document.documentElement.style.removeProperty("--edge-drop");
  };
}
