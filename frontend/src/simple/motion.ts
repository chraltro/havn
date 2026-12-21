/* The motion values of docs/internal/simple-view-design.md; the CSS reads its own from simple.css. */
export const EASE = "cubic-bezier(0.2, 0, 0, 1)";
export const LEAVE_MS = 120;
export const ENTER_MS = 180;
export const HEIGHT_MS = 200;
export const TRAVEL_MS = 220;
export const PENDING_AFTER_MS = 300;

export function reducedMotion(): boolean {
  return !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** `element.animate` where the browser has it; tests and old browsers just see the end state. */
export function animate(el: HTMLElement, frames: Keyframe[], duration: number) {
  return el.animate?.(frames, { duration, easing: EASE });
}
