/**
 * An iPhone keeps its own place in the page beside the one the page knows of. When a long page that was
 * scrolled gives way to one that fits the screen, or the keyboard closes, that place can be left as far down as
 * the clock's strip is high: the top line stands behind the strip, and there is nothing to scroll back. The
 * page reads 0 all the while, so asking for 0 changes nothing. A scroll there and back does.
 *
 * The same happens when the page is pulled down to load it again. The browser makes room for its spinner, the
 * new page is put at its top without that room, and when the room is taken away the page is moved up by as much.
 * That is after the page has loaded, and nothing tells the page. So it is put back several times, until the
 * spinner is sure to be gone. simple.css gives every page that much to scroll, so the top line is never out of reach.
 */
const touch = () => !!window.matchMedia?.("(pointer: coarse)").matches;

/** The spinner's room, also in a browser set to show pages smaller. The same number is in simple.css. */
const SPINNER = 80;
const AFTER_LOADING = [350, 800, 1500, 2500, 4000, 6000];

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
  let timer: ReturnType<typeof setTimeout>;
  let loading: ReturnType<typeof setTimeout>[] = [];
  const settled = () => {
    loading.forEach(clearTimeout);
    loading = [];
  };
  const loaded = () => {
    settled();
    if (!touch()) return;
    const page = window.location.href;
    loading = AFTER_LOADING.map((ms) =>
      setTimeout(() => {
        if (window.location.href !== page) return settled();
        if (window.scrollY > 1 && window.scrollY <= SPINNER && !writing()) window.scrollTo(0, 0);
        else topInPlace();
      }, ms),
    );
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
  // From here on the page stands where somebody moved it.
  document.addEventListener("touchmove", settled, { passive: true });
  window.visualViewport?.addEventListener("resize", moved);
  window.visualViewport?.addEventListener("scroll", moved);
  // The page has often finished loading before this part of it is there to hear so.
  loaded();
  return () => {
    clearTimeout(timer);
    settled();
    document.removeEventListener("focusout", later);
    document.removeEventListener("visibilitychange", seen);
    window.removeEventListener("pageshow", loaded);
    document.removeEventListener("touchmove", settled);
    window.visualViewport?.removeEventListener("resize", moved);
    window.visualViewport?.removeEventListener("scroll", moved);
  };
}
