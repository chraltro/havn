/**
 * An iPhone enlarges a page by itself when a field with small letters is written in, and keeps that with the tab:
 * through the next page and through a reload. In a browser set to show pages smaller than usual the page is then
 * wider than the screen for good. It is put back, unless two fingers did it.
 */
const FULL = "havn_fit_loaded";
const ENOUGH = 60_000;

let byHand = false;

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
  if (!view || byHand || !apple() || tooWide() === 1) return;
  const rule = view.content;
  // A page that stands at its smallest size follows when the smallest size changes. So this one becomes the
  // smallest for a moment, and then the page's own rule is back.
  view.content = `${rule.replace(/, maximum-scale=[\d.]+/, "")}, minimum-scale=${tooWide().toFixed(4)}, maximum-scale=5.0`;
  await nextFrame();
  view.content = rule;
  await nextFrame();
  await nextFrame();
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

/** The page somebody made larger has been left. */
export function leaveZoom() {
  byHand = false;
  void fitScreen();
}

export function keepScreenFit(): () => void {
  let timer: ReturnType<typeof setTimeout>;
  const soon = (opening: boolean) => {
    clearTimeout(timer);
    // The phone puts back what it kept a moment after the page is there.
    timer = setTimeout(() => void fitScreen(opening), 350);
  };
  const opened = () => soon(true);
  const written = () => soon(false);
  const seen = () => {
    if (document.visibilityState === "visible") soon(false);
  };
  const fingers = (e: TouchEvent) => {
    if (e.touches.length > 1) byHand = true;
  };
  if (document.readyState === "complete") opened();
  window.addEventListener("pageshow", opened);
  document.addEventListener("focusout", written);
  document.addEventListener("visibilitychange", seen);
  document.addEventListener("touchstart", fingers, { passive: true });
  return () => {
    clearTimeout(timer);
    byHand = false;
    window.removeEventListener("pageshow", opened);
    document.removeEventListener("focusout", written);
    document.removeEventListener("visibilitychange", seen);
    document.removeEventListener("touchstart", fingers);
  };
}
