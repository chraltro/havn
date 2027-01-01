/**
 * What is scrolled gives a little when it is pulled past its end, and springs back when it is let go.
 *
 * pullToLoad.ts switches off the browser's own, since the browser's spinner comes with it. Nothing is given a
 * transform: what is fixed to the screen inside a moved element would then move to the element's own corner.
 */
const FARTHEST = 90;
const BACK_MS = 320;

/** The further the finger is, the less it moves: half the way in the beginning, and never past the farthest. */
export const give = (by: number) => Math.sign(by) * FARTHEST * (1 - 1 / ((Math.abs(by) * 0.55) / FARTHEST + 1));

/** The nearest element round what is touched that scrolls up and down by itself. */
export function scrollerOf(target: EventTarget | null): HTMLElement | null {
  for (let el = target instanceof Element ? target : null; el && el !== document.body; el = el.parentElement) {
    if (el instanceof HTMLElement && el.scrollHeight > el.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(el).overflowY)) return el;
  }
  return null;
}

export function atEnd(scroller: HTMLElement | null): boolean {
  const el = scroller ?? document.documentElement;
  const at = scroller ? scroller.scrollTop : window.scrollY;
  return at > 0 && at + (scroller ? el.clientHeight : window.innerHeight) >= el.scrollHeight - 1;
}

export interface Pulled {
  /** How far the finger is past the end: down is more than 0, up is less. */
  to: (by: number) => void;
  letGo: () => void;
  /** At once, without the way back. */
  stop: () => void;
}

/** Take hold of what is scrolled. Down moves what is in it; up makes room under it and scrolls there. */
export function takeHold(scroller: HTMLElement | null): Pulled {
  const main = document.querySelector<HTMLElement>("main");
  const inside = scroller ? ([...scroller.children] as HTMLElement[]) : main ? [main] : [];
  const loose = inside.filter((el) => el.style && !/fixed|absolute|sticky/.test(getComputedStyle(el).position));
  const before = loose.map((el) => [el, el.style.position, el.style.top] as const);
  const room = scroller ?? document.body;
  const padding = room.style.paddingBottom;
  const had = parseFloat(getComputedStyle(room).paddingBottom) || 0;
  let now = 0;
  let frame = 0;

  const stop = () => {
    cancelAnimationFrame(frame);
    for (const [el, position, top] of before) Object.assign(el.style, { position, top });
    room.style.paddingBottom = padding;
  };
  const show = (px: number) => {
    now = px;
    if (px >= 0) {
      for (const [el] of before) Object.assign(el.style, { position: "relative", top: `${px}px` });
    } else {
      room.style.paddingBottom = `${had - px}px`;
      if (scroller) scroller.scrollTop = scroller.scrollHeight;
      else window.scrollTo(0, document.documentElement.scrollHeight);
    }
  };
  return {
    to: (by) => show(give(by)),
    stop,
    letGo: () => {
      const from = now;
      const begun = performance.now();
      if (!from || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return stop();
      const step = (at: number) => {
        const left = 1 - Math.min(1, Math.max(0, at - begun) / BACK_MS);
        if (left <= 0) return stop();
        show(from * left ** 3);
        frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    },
  };
}
