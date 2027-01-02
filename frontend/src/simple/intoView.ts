import { reducedMotion } from "./motion";

/** The air over a line that has moved up, under what stands at the top of the window. */
const OVER = 72;
/** With so much of what opened to be seen, nothing has to move. */
const ENOUGH = 220;

/** What was opened low on the screen is moved up, so that it is seen that something opened. The line that was pressed stays in view. */
export function intoView(line: HTMLElement | null, opened: HTMLElement | null) {
  if (!line || !opened) return;
  requestAnimationFrame(() => {
    const roll = line.closest<HTMLElement>(".sv-sheet, .hb-sheet, .hb-roll");
    const foot = roll ? null : document.querySelector(".hb-foot, .sv-bar");
    const end = Math.min(roll?.getBoundingClientRect().bottom ?? Infinity, foot?.getBoundingClientRect().height ? foot.getBoundingClientRect().top : Infinity, window.innerHeight);
    const box = opened.getBoundingClientRect();
    const hidden = box.bottom - end;
    if (hidden <= 0 || end - box.top >= ENOUGH) return;
    const by = Math.min(hidden + 16, line.getBoundingClientRect().top - (roll?.getBoundingClientRect().top ?? 0) - OVER);
    if (by > 0) (roll ?? window).scrollBy?.({ top: by, behavior: reducedMotion() ? "auto" : "smooth" });
  });
}
