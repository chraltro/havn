/**
 * An iPhone enlarges a page by itself when a field with small letters is written in, and keeps that with the tab:
 * through the next page and through a reload. In a browser set to show pages smaller than usual the page is then
 * wider than the screen for good. Going back does the same: the phone puts back the size it kept for the step, also
 * when that step only closes what came up over the page. It is put back, unless two fingers did it.
 */
const FULL = "havn_fit_loaded";
const ENOUGH = 60_000;

/** The phone puts back what it kept a moment after the page is there. */
const SETTLED_MS = 350;
/** The page has grown, and is not to be seen like that for longer than it takes the phone to be done. */
const GROWN_MS = 80;
/** After a step back it is done when its own movement is over, which can be a good while. */
const BACK_MS = [900, 1800];
/** So long after two fingers are lifted the phone may still be saying what they did. */
const LIFTED_MS = 1000;
/** A phone that will not have it is not argued with. */
const TRIES = 4;
const TRIES_MS = 3000;

let byHand = false;
let busy = false;
let tries: number[] = [];

const apple = () => !!window.matchMedia?.("(pointer: coarse)").matches && !!window.CSS?.supports?.("font", "-apple-system-body");

/** How many times wider than the screen the page is. */
function tooWide(): number {
  const seen = window.visualViewport?.width ?? 0;
  const laidOut = document.documentElement.clientWidth;
  return seen > 0 && laidOut > seen + 2 ? laidOut / seen : 1;
}

const nextFrame = () => new Promise<void>((done) => requestAnimationFrame(() => done()));

/** Put the page back to the width of the screen. */
export async function fitScreen(opening = false) {
  const view = document.querySelector<HTMLMetaElement>('meta[name="viewport"]');
  if (!view || busy || byHand || !apple() || tooWide() === 1) return;
  busy = true;
  try {
    await shrink(view);
  } finally {
    busy = false;
  }
  if (!opening || tooWide() === 1) return;
  // A page that is opened again, and not reloaded, starts at its own size. Never twice in a row.
  try {
    if (Date.now() - Number(sessionStorage.getItem(FULL) ?? 0) < ENOUGH) return;
    sessionStorage.setItem(FULL, String(Date.now()));
  } catch {
    return;
  }
  location.replace(location.href);
}

async function shrink(view: HTMLMetaElement) {
  const rule = view.content;
  // A page that stands at its smallest size follows when the smallest size changes. So this one becomes the
  // smallest for a moment, and then the page's own rule is back.
  view.content = `${rule.replace(/, maximum-scale=[\d.]+/, "")}, minimum-scale=${tooWide().toFixed(4)}, maximum-scale=5.0`;
  await nextFrame();
  view.content = rule;
  await nextFrame();
  await nextFrame();
}

/** The page somebody made larger has been left. */
export function leaveZoom() {
  byHand = false;
  void fitScreen();
}

/** A field that is written in has made the page larger, and it is put back when the field is left. */
const writing = () => !!document.activeElement?.matches("input, textarea, select, [contenteditable]");

/** Started once, for every page there is. */
export function keepScreenFit(): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let first = false;
  /** How much too wide the page was when two fingers were put on it; null when it is not their doing. */
  let held: number | null = null;
  let lifted: ReturnType<typeof setTimeout> | undefined;
  let late: ReturnType<typeof setTimeout>[] = [];
  const soon = (opening: boolean, after = SETTLED_MS) => {
    first ||= opening;
    clearTimeout(timer);
    timer = setTimeout(() => {
      const again = first;
      first = false;
      void fitScreen(again);
    }, after);
  };
  const opened = () => soon(true);
  const written = () => soon(false);
  const seen = () => {
    if (document.visibilityState === "visible") soon(false);
  };
  const back = () => {
    // What two fingers made larger stays so only where that is offered (useZoom).
    if (!document.documentElement.classList.contains("sv-zoom")) byHand = false;
    soon(false);
    late.forEach(clearTimeout);
    late = BACK_MS.map((ms) => setTimeout(() => held === null && !writing() && void fitScreen(), ms));
  };
  const resized = () => {
    const now = tooWide();
    if (held !== null) {
      byHand = now > Math.max(1, held);
      return;
    }
    if (now === 1) byHand = false;
    else if (!byHand && !busy && !writing()) {
      const at = Date.now();
      tries = tries.filter((t) => at - t < TRIES_MS);
      if (tries.length >= TRIES) return;
      tries.push(at);
      soon(false, GROWN_MS);
    }
  };
  const down = (e: TouchEvent) => {
    if (e.touches.length < 2) return;
    clearTimeout(lifted);
    held ??= tooWide();
  };
  const up = (e: TouchEvent) => {
    if (held === null || e.touches.length > 1) return;
    clearTimeout(lifted);
    lifted = setTimeout(() => {
      resized();
      held = null;
      if (!byHand) soon(false, 0);
    }, LIFTED_MS);
  };
  const screen = window.visualViewport;
  if (document.readyState === "complete") opened();
  window.addEventListener("pageshow", opened);
  window.addEventListener("popstate", back);
  document.addEventListener("focusout", written);
  document.addEventListener("visibilitychange", seen);
  document.addEventListener("touchstart", down, { passive: true });
  document.addEventListener("touchend", up, { passive: true });
  document.addEventListener("touchcancel", up, { passive: true });
  screen?.addEventListener?.("resize", resized);
  return () => {
    clearTimeout(timer);
    clearTimeout(lifted);
    late.forEach(clearTimeout);
    byHand = false;
    tries = [];
    window.removeEventListener("pageshow", opened);
    window.removeEventListener("popstate", back);
    document.removeEventListener("focusout", written);
    document.removeEventListener("visibilitychange", seen);
    document.removeEventListener("touchstart", down);
    document.removeEventListener("touchend", up);
    document.removeEventListener("touchcancel", up);
    screen?.removeEventListener?.("resize", resized);
  };
}
