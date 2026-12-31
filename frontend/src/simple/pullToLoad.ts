import "./pull.css";

/**
 * Pulling the page down loads it again, on an iPhone and an iPad.
 *
 * The browser has a pull of its own, and moves the page up by its spinner's height when it is done, after the new
 * page is there. What is at the top then stands behind the bar, or behind the clock. So the browser's is switched
 * off and this one is there instead: it lies on top of the page and never moves it.
 */
const FAR_ENOUGH = 110;
const FARTHEST = 170;
/** A finger that has rested this long is about to mark text or to carry something. */
const RESTED = 500;

/** Only these browsers know the property, whatever they are called. */
const handheldSafari = () => !!window.CSS?.supports?.("-webkit-touch-callout", "none") && navigator.maxTouchPoints > 0;

/** Whether what is touched moves by itself, or has something above it that could still be scrolled to. */
function hasUseForIt(target: EventTarget | null): boolean {
  for (let el = target instanceof Element ? target : null; el && el !== document.documentElement; el = el.parentElement) {
    if (el !== document.body && el.scrollTop !== 0) return true;
    if (el.matches("dialog, [role='dialog'], [aria-modal='true'], input[type='range']")) return true;
    const { touchAction, overscrollBehaviorY, overflowY } = getComputedStyle(el);
    if (/none|pan-x/.test(touchAction)) return true;
    if (/contain|none/.test(overscrollBehaviorY) && /auto|scroll/.test(overflowY) && el.scrollHeight > el.clientHeight) return true;
  }
  return false;
}

function ring(): HTMLElement {
  const made = document.createElement("div");
  made.className = "hv-pull";
  made.setAttribute("aria-hidden", "true");
  made.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22"><circle cx="12" cy="12" r="9" pathLength="100" /></svg>';
  document.body.append(made);
  return made;
}

export function pullToLoad(load = () => window.location.reload()): () => void {
  if (!handheldSafari()) return () => {};
  const root = document.documentElement;
  const before = root.style.overscrollBehaviorY;
  root.style.overscrollBehaviorY = "none";

  let from: { x: number; y: number; at: number } | null = null;
  let shown: HTMLElement | null = null;
  let by = 0;
  let loading = false;

  const away = () => {
    from = null;
    by = 0;
    if (loading) return;
    shown?.remove();
    shown = null;
  };
  const start = (e: TouchEvent) => {
    away();
    const zoomed = (window.visualViewport?.scale ?? 1) > 1.01;
    if (loading || e.touches.length !== 1 || window.scrollY > 1 || zoomed || hasUseForIt(e.target)) return;
    if (document.activeElement?.matches("input, textarea, [contenteditable='true']")) return;
    from = { x: e.touches[0].clientX, y: e.touches[0].clientY, at: performance.now() };
  };
  const move = (e: TouchEvent) => {
    if (!from) return;
    if (e.touches.length !== 1 || !e.cancelable) return away();
    const down = e.touches[0].clientY - from.y;
    if (!shown) {
      const aside = Math.abs(e.touches[0].clientX - from.x);
      if (down === 0 && aside === 0) return;
      if (down <= aside || performance.now() - from.at > RESTED) return away();
      shown = ring();
    }
    // From here on the finger is ours, also on its way up again.
    e.preventDefault();
    by = Math.max(0, Math.min(down, FARTHEST));
    shown.style.setProperty("--pulled", String(Math.min(1, by / FAR_ENOUGH)));
    shown.toggleAttribute("data-enough", by >= FAR_ENOUGH);
  };
  const end = () => {
    if (!shown || by < FAR_ENOUGH) return away();
    from = null;
    loading = true;
    shown.toggleAttribute("data-loading", true);
    load();
    // Still here: somebody was asked whether to leave what they were writing, and stayed.
    setTimeout(() => {
      loading = false;
      away();
    }, 8000);
  };
  document.addEventListener("touchstart", start, { passive: true });
  document.addEventListener("touchmove", move, { passive: false });
  document.addEventListener("touchend", end);
  document.addEventListener("touchcancel", away);
  return () => {
    root.style.overscrollBehaviorY = before;
    loading = false;
    away();
    document.removeEventListener("touchstart", start);
    document.removeEventListener("touchmove", move);
    document.removeEventListener("touchend", end);
    document.removeEventListener("touchcancel", away);
  };
}
