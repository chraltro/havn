/** Call `fn` every `ms` while the page is on the screen, and at once when it comes back. Returns what stops it. */
export function whileSeen(fn, ms) {
  const seen = () => document.visibilityState !== "hidden";
  const timer = setInterval(() => { if (seen()) fn(); }, ms);
  const back = () => { if (seen()) fn(); };
  document.addEventListener("visibilitychange", back);
  return () => { clearInterval(timer); document.removeEventListener("visibilitychange", back); };
}
