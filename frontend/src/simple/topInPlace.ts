/**
 * An iPhone keeps its own place in the page beside the one the page knows of. When a long page that was
 * scrolled gives way to one that fits the screen, or the keyboard closes, that place can be left as far down as
 * the clock's strip is high: the top line stands behind the strip, and there is nothing to scroll back. The
 * page reads 0 all the while, so asking for 0 changes nothing. A scroll there and back does.
 */
const touch = () => !!window.matchMedia?.("(pointer: coarse)").matches;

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

/** After the keyboard, after another app, and when the phone itself says that the page stands too high. */
export function keepTopInPlace(): () => void {
  let timer: ReturnType<typeof setTimeout>;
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
  window.addEventListener("pageshow", later);
  window.visualViewport?.addEventListener("resize", moved);
  window.visualViewport?.addEventListener("scroll", moved);
  return () => {
    clearTimeout(timer);
    document.removeEventListener("focusout", later);
    document.removeEventListener("visibilitychange", seen);
    window.removeEventListener("pageshow", later);
    window.visualViewport?.removeEventListener("resize", moved);
    window.visualViewport?.removeEventListener("scroll", moved);
  };
}
