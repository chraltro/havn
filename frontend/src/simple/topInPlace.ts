/**
 * An iPhone keeps its own place in the page beside the one the page knows of. When a long page that was
 * scrolled gives way to one that fits the screen, or the keyboard closes, that place can be left as far down as
 * the clock's strip is high: the top line stands behind the strip, and there is nothing to scroll back. The
 * page reads 0 all the while, so asking for 0 changes nothing. A scroll there and back does.
 *
 * A browser's own spinner, for loading the page again, moves the page up by its height some time after the page has
 * loaded. pullToLoad.ts keeps that spinner away where it does harm. For one that opens all the same, simple.css gives
 * every page a little to scroll, so the top line stays in reach, and a page just loaded that stands a little down with
 * no finger having taken it there is put back.
 */
const touch = () => !!window.matchMedia?.("(pointer: coarse)").matches;

/** The spinner's room in the phone's own measure, and how long the page is left alone after a finger. */
const SPINNER = 60;
const AFTER_A_FINGER = 300;
const FINGER = ["touchstart", "touchmove", "touchend", "touchcancel"] as const;
const AFTER_LOADING = [350, 800, 1500, 2500, 4000, 6000, 9000];
/** Later than this, something on the page itself has moved it. */
const JUST_LOADED = 15_000;

/** The spinner's room in the page's measure, and a little more: a browser set to show pages smaller has more of the page in it. */
function most(): number {
  const { width, height } = window.screen;
  const across = window.innerWidth > window.innerHeight ? Math.max(width, height) : Math.min(width, height);
  return Math.ceil(SPINNER * Math.max(1.25, across > 0 ? window.innerWidth / across : 1)) + 8;
}

let under = false;

/** Put the top of the page under the phone's own strip again, when the page is at its top. */
export function topInPlace() {
  if (under || !touch() || window.scrollY > 1) return;
  // Two fingers have made the page larger, or somebody is writing: the phone is where they want it.
  if ((window.visualViewport?.scale ?? 1) > 1.01 || writing()) return;
  under = true;
  const root = document.documentElement;
  const before = root.style.minHeight;
  root.style.minHeight = `${window.innerHeight + 2}px`;
  window.scrollTo(0, 1);
  requestAnimationFrame(() => {
    window.scrollTo(0, 0);
    root.style.minHeight = before;
    under = false;
  });
}

const writing = () => {
  const at = document.activeElement;
  return at instanceof HTMLElement && (at.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName));
};

/** After a page has loaded, the keyboard and another app, and when the phone itself says that the page stands too high. */
export function keepTopInPlace(): () => void {
  if (!touch()) return () => {};
  let timer: ReturnType<typeof setTimeout>;
  let resting: ReturnType<typeof setTimeout>;
  let loading: ReturnType<typeof setTimeout>[] = [];
  let down = false;
  let dragged = false;
  let lifted = -Infinity;
  // Whether it was a finger that took the page away from its top.
  let byHand = false;
  let since = 0;

  const putBack = () => {
    // Below its top the page is still held down by the spinner, or by somebody who pulls it again.
    if (window.scrollY < -1 || down || byHand || writing() || (window.visualViewport?.scale ?? 1) > 1.01) return;
    if (window.scrollY <= 1) return topInPlace();
    if (window.scrollY > most() || performance.now() - since > JUST_LOADED) return;
    window.scrollTo(0, 0);
    // The browser may still be moving the page, and then it wins.
    rest(400);
  };
  const rest = (ms: number) => {
    clearTimeout(resting);
    resting = setTimeout(() => window.scrollY > 1 && putBack(), ms);
  };
  const scrolled = () => {
    if (window.scrollY <= 1) byHand = false;
    else if (dragged && (down || performance.now() - lifted < AFTER_A_FINGER)) byHand = true;
    else if (!byHand) rest(120);
  };
  const finger = (e: TouchEvent) => {
    if (e.type === "touchstart") dragged = false;
    if (e.type === "touchmove") dragged = true;
    down = e.touches.length > 0;
    if (down) return;
    lifted = performance.now();
    if (!byHand && window.scrollY > 1) rest(120);
  };
  const loaded = () => {
    loading.forEach(clearTimeout);
    since = performance.now();
    document.documentElement.style.setProperty("--spinner", `${most()}px`);
    loading = AFTER_LOADING.map((ms) => setTimeout(putBack, ms));
  };
  // The keyboard takes a moment to leave, and moves the page while it does.
  const later = () => {
    clearTimeout(timer);
    timer = setTimeout(topInPlace, 350);
  };
  const moved = () => {
    if ((window.visualViewport?.offsetTop ?? 0) > 1) later();
  };
  const seen = () => {
    if (document.visibilityState === "visible") later();
  };
  document.addEventListener("focusout", later);
  document.addEventListener("visibilitychange", seen);
  window.addEventListener("pageshow", loaded);
  window.addEventListener("scroll", scrolled, { passive: true });
  for (const what of FINGER) document.addEventListener(what, finger, { passive: true });
  window.visualViewport?.addEventListener("resize", moved);
  window.visualViewport?.addEventListener("scroll", moved);
  // The page has often finished loading before this part of it is there to hear so.
  loaded();
  return () => {
    clearTimeout(timer);
    clearTimeout(resting);
    loading.forEach(clearTimeout);
    document.removeEventListener("focusout", later);
    document.removeEventListener("visibilitychange", seen);
    window.removeEventListener("pageshow", loaded);
    window.removeEventListener("scroll", scrolled);
    for (const what of FINGER) document.removeEventListener(what, finger);
    window.visualViewport?.removeEventListener("resize", moved);
    window.visualViewport?.removeEventListener("scroll", moved);
  };
}
