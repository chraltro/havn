import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { EASE, reducedMotion } from "../motion";

/*
 * Moving a tile by hand. Held for a moment, or taken by its grip, it lifts and follows the finger; the others slide out of
 * its way while it is moved, and it settles where it is let go. While it is held nothing is drawn again: the tiles get
 * their places as styles on the elements and slide by `transform`, which the browser moves as finished pictures.
 */

/** How long a tile is held before it lifts, and how far a finger may slip meanwhile. */
const HOLD_MS = 380;
const SLIP = 9;
const SLIDE_MS = 260;
/** While one is moved in a list where they all stand under each other, none is taller than this. */
const FOLDED = 240;
/** The page goes along when the finger is this near its top or bottom, faster the nearer it is. */
const EDGE = 90;
const FASTEST = 16;
const HUSH_MS = 80;

export type Styles = Record<string, string>;

export interface At {
  /** The tile the pointer is over, other than the one that is moved. */
  over: string | null;
  dx: number;
  dy: number;
  width: number;
}

/** How a page lets its tiles be arranged: `now` is any value that says where they all are. */
export interface Arrangement<A> {
  start: (list: HTMLElement) => A;
  /** Where they would be with `id` held at `at`; `now` itself when that changes nothing. */
  next: (now: A, id: string, at: At) => A;
  styles: (now: A) => Record<string, Styles>;
  /** Classes the list has while something is moved in it. */
  className?: string;
  /** They stand under each other: the tall ones are cut while one is moved, so that it is never far to the next. */
  folds?: boolean;
  /** Saves it. The tiles stay where they were put until it is over. */
  done: (id: string, now: A) => unknown;
}

interface Options<A> {
  list: RefObject<HTMLElement | null>;
  /** Off for somebody who may not move anything. */
  on: boolean;
  arrangement: Arrangement<A>;
  /** Changes when the page has drawn the tiles in another order, which is when the styles given by hand go. */
  drawn: unknown;
  /** The styles the page itself gives the tiles. */
  resting?: () => Record<string, Styles>;
  /** The page itself gives the list the class of the arrangement. */
  classed?: boolean;
  /** Called just before the new order is drawn. */
  settle?: () => void;
  locked?: (id: string) => boolean;
  /** A tile was held: what else can be done with it. Called again with null once it is moved. */
  onHold?: (id: string | null, x: number, y: number) => void;
}

const NOT_HERE = "input, select, textarea, [contenteditable=true], .sv-tile-panel, .hv-card, .sv-corner, [role=menu]";

const cellsOf = (list: HTMLElement) => [...list.querySelectorAll<HTMLElement>(":scope > [data-tile]")];

const put = (el: HTMLElement, styles: Styles) => Object.entries(styles).forEach(([k, v]) => el.style.setProperty(k, v));

const settled = (el: HTMLElement) => el.getAnimations?.().forEach((a) => a.id === "slide" && a.cancel());

function slide(el: HTMLElement, x: number, y: number) {
  if (reducedMotion() || (Math.abs(x) < 1 && Math.abs(y) < 1)) return;
  el.animate?.([{ transform: `translate3d(${x}px, ${y}px, 0)` }, { transform: "none" }], { duration: SLIDE_MS, easing: EASE, id: "slide" });
}

/** The press that ends a move is no press on what is in the tile. */
const hush = (e: Event) => {
  e.preventDefault();
  e.stopPropagation();
};

interface Held<A> {
  id: string;
  el: HTMLElement;
  pointer: number;
  /** Where the pointer was in the page when the tile lifted, and where in the window it is now. */
  from: [number, number];
  at: [number, number];
  /** Where in the tile it is held. */
  grip: [number, number];
  first: A;
  now: A;
  /** The tile the last move was made for: nothing more happens over it until the pointer has left it. */
  last: string | null;
  moved: boolean;
  frame: number;
}

export function useLift<A>(options: Options<A>) {
  const given = useRef(options);
  given.current = options;
  const held = useRef<Held<A> | null>(null);
  const left = useRef<(() => void) | null>(null);
  const dropped = useRef<(keep: boolean) => void>(() => {});
  const { list, on, drawn } = options;

  const clean = () => {
    left.current?.();
    left.current = null;
  };
  // The page has drawn them where they were put. Drawn otherwise while one is held, it is let go of.
  useLayoutEffect(() => {
    if (held.current) dropped.current(false);
    else clean();
  }, [drawn]);
  useEffect(() => clean, []);

  /** Gives the tiles their places for `now`, and lets them slide there from where they are seen. */
  const arrange = (h: Held<A>, now: A, begin?: () => void) => {
    const box = list.current;
    if (!box) return;
    const cells = cellsOf(box).filter((el) => el !== h.el);
    const was = cells.map((el) => el.getBoundingClientRect());
    cells.forEach(settled);
    h.now = now;
    const styles = given.current.arrangement.styles(now);
    cellsOf(box).forEach((el) => put(el, styles[el.dataset.tile!] ?? {}));
    begin?.();
    // One that comes from far outside the window comes from just outside it.
    const far = window.innerHeight * 0.7;
    cells.forEach((el, i) => {
      const at = el.getBoundingClientRect();
      slide(el, was[i].left - at.left, Math.max(-far, Math.min(far, was[i].top - at.top)));
    });
  };

  /** Where in the window the tile that is held has its place, wherever it is seen. */
  const placeOf = (h: Held<A>, box: HTMLElement) => {
    const frame = box.getBoundingClientRect();
    return [frame.left + h.el.offsetLeft - box.offsetLeft, frame.top + h.el.offsetTop - box.offsetTop];
  };
  const shift = (h: Held<A>, box: HTMLElement) => {
    const [left, top] = placeOf(h, box);
    return [h.at[0] - h.grip[0] - left, h.at[1] - h.grip[1] - top];
  };

  /** The first move: until then it was held, and nothing else on the page has changed. */
  const begin = (h: Held<A>, box: HTMLElement) => {
    h.moved = true;
    given.current.onHold?.(null, 0, 0);
    const { className, folds } = given.current.arrangement;
    const cells = cellsOf(box);
    arrange(h, h.now, () => {
      if (className) box.classList.add(className);
      if (!folds) return;
      cells.forEach((el) => el.toggleAttribute("data-cut", el.offsetHeight > FOLDED));
      h.grip[1] = Math.min(h.grip[1], h.el.offsetHeight - 24);
      window.scrollBy(0, placeOf(h, box)[1] - (h.at[1] - h.grip[1]));
      h.from[1] = h.at[1] + window.scrollY;
    });
    left.current = () => {
      if (className && !given.current.classed) box.classList.remove(className);
      const resting = given.current.resting?.() ?? {};
      const mine = Object.keys(Object.values(given.current.arrangement.styles(h.now))[0] ?? {});
      cellsOf(box).forEach((el) => {
        mine.forEach((k) => el.style.removeProperty(k));
        put(el, resting[el.dataset.tile!] ?? {});
      });
    };
  };

  /** Full height again, with the one that was moved where it was let go. */
  const unfold = (h: Held<A>, box: HTMLElement, now: A) =>
    arrange(h, now, () => {
      if (!given.current.arrangement.folds) return;
      cellsOf(box).forEach((el) => el.removeAttribute("data-cut"));
      window.scrollBy(0, placeOf(h, box)[1] - Math.max(EDGE, h.at[1] - h.grip[1]));
    });

  /** The tiles as they are with the pointer where it is now. */
  const step = (h: Held<A>, box: HTMLElement) => {
    const [x, y] = h.at;
    const frame = box.getBoundingClientRect();
    const [inX, inY] = [x - frame.left + box.offsetLeft, y - frame.top + box.offsetTop];
    const under = cellsOf(box).find((el) => inX >= el.offsetLeft && inX < el.offsetLeft + el.offsetWidth && inY >= el.offsetTop && inY < el.offsetTop + el.offsetHeight);
    const over = under && under !== h.el ? under.dataset.tile! : null;
    if (over !== h.last) h.last = null;
    const next = given.current.arrangement.next(h.now, h.id, {
      over: h.last ? null : over,
      dx: x - h.from[0],
      dy: y + window.scrollY - h.from[1],
      width: box.clientWidth,
    });
    if (next !== h.now) {
      h.last = over;
      arrange(h, next);
    }
  };

  const follow = () => {
    const h = held.current;
    const box = list.current;
    if (!h || !box) return;
    h.frame = requestAnimationFrame(follow);
    if (h.moved) {
      const y = h.at[1];
      const below = y - (window.innerHeight - EDGE);
      const by = y < EDGE ? y - EDGE : below > 0 ? below : 0;
      if (by) window.scrollBy(0, (Math.max(-EDGE, Math.min(EDGE, by)) / EDGE) * FASTEST);
      step(h, box);
    }
    if (!h.moved) return;
    const [dx, dy] = shift(h, box);
    h.el.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;
  };

  const lift = (el: HTMLElement, pointer: number, x: number, y: number) => {
    const box = list.current;
    if (!box || held.current) return;
    clean();
    const { arrangement } = given.current;
    const first = arrangement.start(box);
    settled(el);
    const at = el.getBoundingClientRect();
    const h: Held<A> = { id: el.dataset.tile!, el, pointer, from: [x, y + window.scrollY], at: [x, y], grip: [x - at.left, y - at.top], first, now: first, last: null, moved: false, frame: 0 };
    held.current = h;
    el.classList.add("sv-lifted");
    document.documentElement.dataset.lifting = "";
    window.getSelection?.()?.removeAllRanges();
    window.addEventListener("click", hush, true);
    h.frame = requestAnimationFrame(follow);
  };

  const drop = (keep: boolean) => {
    const h = held.current;
    if (!h) return;
    held.current = null;
    cancelAnimationFrame(h.frame);
    const box = list.current;
    if (keep && h.moved && box) step(h, box);
    // A click that comes of this very press is over by then, and the next one is a real one.
    const { arrangement, settle, onHold } = given.current;
    if (h.moved || onHold) setTimeout(() => window.removeEventListener("click", hush, true), HUSH_MS);
    else window.removeEventListener("click", hush, true);
    delete document.documentElement.dataset.lifting;
    const changed = keep && h.moved && h.now !== h.first;
    if (h.moved && box) unfold(h, box, changed ? h.now : h.first);
    const [x, y] = h.moved && box ? shift(h, box) : [0, 0];
    h.el.style.transform = "";
    h.el.classList.remove("sv-lifted");
    slide(h.el, x, y);
    if (!changed) return clean();
    const mine = left.current;
    settle?.();
    const over = () => left.current === mine && clean();
    Promise.resolve(arrangement.done(h.id, h.now)).then(over, over);
  };

  dropped.current = drop;
  const begun = useRef((_h: Held<A>) => {});
  begun.current = (h) => list.current && begin(h, list.current);
  const lifted = useRef(lift);
  lifted.current = lift;

  useEffect(() => {
    const box = list.current;
    if (!box || !on) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let from: { x: number; y: number; id: number } | null = null;
    const forget = () => {
      clearTimeout(timer);
      from = null;
    };
    const down = (e: PointerEvent) => {
      forget();
      const target = e.target as HTMLElement;
      const el = target.closest<HTMLElement>("[data-tile]");
      if (e.button !== 0 || e.isPrimary === false || !el || el.parentElement !== box || target.closest(NOT_HERE) || given.current.locked?.(el.dataset.tile!)) return;
      if (target.closest(".sv-grip")) {
        e.preventDefault();
        return lifted.current(el, e.pointerId, e.clientX, e.clientY);
      }
      const start = (from = { x: e.clientX, y: e.clientY, id: e.pointerId });
      timer = setTimeout(() => {
        from = null;
        lifted.current(el, start.id, start.x, start.y);
        if (!held.current) return;
        navigator.vibrate?.(12);
        given.current.onHold?.(el.dataset.tile!, start.x, start.y);
      }, HOLD_MS);
    };
    const move = (e: PointerEvent) => {
      if (from && Math.hypot(e.clientX - from.x, e.clientY - from.y) > SLIP) forget();
      const h = held.current;
      if (!h || e.pointerId !== h.pointer) return;
      h.at = [e.clientX, e.clientY];
      if (h.moved || Math.hypot(h.at[0] - h.from[0], h.at[1] + window.scrollY - h.from[1]) <= SLIP / 2) return;
      begun.current(h);
    };
    const up = (e: PointerEvent) => {
      forget();
      if (held.current?.pointer === e.pointerId) dropped.current(true);
    };
    const cancel = (e: PointerEvent) => {
      forget();
      if (held.current?.pointer === e.pointerId) dropped.current(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || !held.current) return;
      e.stopPropagation();
      dropped.current(false);
    };
    // A finger that moves what it holds does not move the page.
    const still = (e: Event) => held.current && e.cancelable && e.preventDefault();
    // A long press brings up the browser's own menu for a link, and a link is dragged as an address.
    const menu = (e: Event) => (held.current || from) && matchMedia?.("(pointer: coarse)").matches && (e.preventDefault(), e.stopPropagation());
    const native = (e: Event) => e.preventDefault();
    box.addEventListener("pointerdown", down);
    box.addEventListener("touchmove", still, { passive: false });
    box.addEventListener("contextmenu", menu, true);
    box.addEventListener("dragstart", native);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    document.addEventListener("keydown", key, true);
    return () => {
      forget();
      dropped.current(false);
      box.removeEventListener("pointerdown", down);
      box.removeEventListener("touchmove", still);
      box.removeEventListener("contextmenu", menu, true);
      box.removeEventListener("dragstart", native);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      document.removeEventListener("keydown", key, true);
    };
  }, [list, on]);
}

/** Tiles one after another: the one that is moved takes the place of the one it is over. */
export function inOrder(folds: boolean, ids: string[], styles: (order: string[]) => Record<string, Styles>, done: (id: string, order: string[]) => unknown): Arrangement<string[]> {
  return {
    folds,
    start: () => ids,
    next(now, id, { over }) {
      const to = over === null ? -1 : now.indexOf(over);
      if (to < 0) return now;
      const rest = now.filter((x) => x !== id);
      return [...rest.slice(0, to), id, ...rest.slice(to)];
    },
    styles(now) {
      const own = styles(now);
      return Object.fromEntries(now.map((id, i) => [id, { order: String(i), ...own[id] }]));
    },
    done,
  };
}
