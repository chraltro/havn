/**
 * With the keyboard up there is little left of a phone's screen. What is pinned to its bottom edge leaves while
 * somebody writes (`data-writing` on the page, read by the style sheets), and the field stands clear of what is
 * left, with the button that sends it. A browser alone only sees to it that the caret is somewhere on the screen.
 */
const TYPED = /^(text|search|email|number|password|tel|url)$/;
const ROOM = 16;

/** A field the keyboard comes up for. */
export const typedIn = (el: EventTarget | null): el is HTMLElement =>
  (el instanceof HTMLTextAreaElement && !el.readOnly) || (el instanceof HTMLInputElement && !el.readOnly && TYPED.test(el.type));

/** The bar stays when its button is the one that sends the field, and when the field stands in it. */
function barStays(field: HTMLElement): boolean {
  if (field.closest(".sv-bar")) return true;
  const form = (field as HTMLInputElement).form?.id;
  return !!form && !field.closest(".sv-ask-row") && !!document.querySelector(`.sv-bar [form="${CSS.escape(form)}"]`);
}

function scroller(el: HTMLElement): HTMLElement | null {
  for (let at = el.parentElement; at && at !== document.body; at = at.parentElement)
    if (at.scrollHeight > at.clientHeight && /auto|scroll/.test(getComputedStyle(at).overflowY)) return at;
  return null;
}

/** The part of the screen the keyboard and what is pinned leave free, in the page's own measure. */
function free(box: HTMLElement | null): { top: number; bottom: number } {
  const seen = window.visualViewport;
  let top = seen?.offsetTop ?? 0;
  let bottom = top + (seen?.height ?? window.innerHeight);
  const over = document.querySelector(".sv-top")?.getBoundingClientRect();
  const under = document.documentElement.hasAttribute("data-writing") ? null : document.querySelector(".sv-bar")?.getBoundingClientRect();
  if (box) {
    const its = box.getBoundingClientRect();
    top = Math.max(top, its.top);
    bottom = Math.min(bottom, its.bottom);
  } else if (over?.height) top = Math.max(top, over.bottom);
  if (!box && under?.height && under.top > top) bottom = Math.min(bottom, under.top);
  return { top: top + ROOM, bottom: bottom - ROOM };
}

/** Move the page just as far as it takes for the whole field to be seen. */
export function bringClear(field: HTMLElement) {
  if (field.closest(".sv-bar")) return;
  const box = scroller(field);
  const { top, bottom } = free(box);
  const row = (field.closest(".sv-ask-row") ?? field).getBoundingClientRect();
  // Longer than what is free: the browser follows the caret in it.
  if (row.height > bottom - top) return;
  const by = row.bottom > bottom ? row.bottom - bottom : row.top < top ? row.top - top : 0;
  if (Math.abs(by) >= 1) (box ?? window).scrollBy(0, by);
}

export function keepWritingInView(): () => void {
  const root = document.documentElement;
  let field: HTMLElement | null = null;
  let frame = 0;
  let timer: ReturnType<typeof setTimeout>;
  const settle = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!field?.isConnected) return;
      // Where the keyboard lies over the page, the end of the page has to come up above it.
      const seen = window.visualViewport;
      const covered = seen && seen.scale < 1.01 ? Math.round(window.innerHeight - seen.height) : 0;
      root.style.setProperty("--keyboard", `${Math.max(0, covered)}px`);
      bringClear(field);
    });
  };
  const stop = () => {
    field = null;
    root.removeAttribute("data-writing");
    root.style.removeProperty("--keyboard");
  };
  const into = (e: FocusEvent) => {
    if (!typedIn(e.target) || !window.matchMedia?.("(pointer: coarse)").matches) return;
    clearTimeout(timer);
    field = e.target;
    root.toggleAttribute("data-writing", !barStays(field));
    settle();
    // The keyboard takes a moment to come up, and not every browser says when it has.
    timer = setTimeout(settle, 400);
  };
  // What was pinned comes back only after the press that ended the writing has reached what it was meant for.
  const out = () => {
    if (!field) return;
    clearTimeout(timer);
    timer = setTimeout(stop, 300);
  };
  document.addEventListener("focusin", into);
  document.addEventListener("focusout", out);
  document.addEventListener("input", settle);
  window.visualViewport?.addEventListener("resize", settle);
  window.addEventListener("resize", settle);
  return () => {
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    stop();
    document.removeEventListener("focusin", into);
    document.removeEventListener("focusout", out);
    document.removeEventListener("input", settle);
    window.visualViewport?.removeEventListener("resize", settle);
    window.removeEventListener("resize", settle);
  };
}
