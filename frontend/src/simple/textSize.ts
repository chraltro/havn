import { useEffect, useLayoutEffect, useSyncExternalStore } from "react";
import { safeGetItem, safeSetItem } from "../safeStorage";

/*
 * How large the text of the simple view is. The sizes are in rem, so they follow
 * what the browser is set to; the text size of an iPhone or iPad and the step
 * somebody chose here come on top. Charts read the same size.
 */
export type TextSize = "normal" | "large" | "largest";

export const TEXT_KEY = "havn_simple_text";
export const TEXT_SIZES: TextSize[] = ["normal", "large", "largest"];

const TIMES: Record<TextSize, number> = { normal: 1, large: 1.2, largest: 1.4 };
/** Past this a phone has room for a word or two on a line. */
const MOST = 2;

const listeners = new Set<() => void>();

export const textSize = (): TextSize => TEXT_SIZES.find((s) => s === safeGetItem(TEXT_KEY)) ?? "normal";

/** What the device's own text size is of the usual one. Only Apple's devices have a font that tells; a Mac has it too, always 13px. */
export function ofDevice(): number {
  if (!window.matchMedia?.("(any-pointer: coarse)").matches || !window.CSS?.supports?.("font", "-apple-system-body")) return 1;
  const probe = document.createElement("span");
  probe.style.cssText = "position:absolute;visibility:hidden;font:-apple-system-body";
  document.body.appendChild(probe);
  const size = parseFloat(getComputedStyle(probe).fontSize);
  probe.remove();
  return size > 17 ? size / 17 : 1;
}

export function applyTextSize() {
  document.documentElement.style.setProperty("--sv-text", String(Math.min(MOST, Math.round(TIMES[textSize()] * ofDevice() * 100) / 100)));
}

export function chooseTextSize(next: TextSize) {
  safeSetItem(TEXT_KEY, next);
  applyTextSize();
  listeners.forEach((f) => f());
}

export function useTextSize(): TextSize {
  return useSyncExternalStore((f) => {
    listeners.add(f);
    return () => listeners.delete(f);
  }, textSize);
}

/** For the root of the simple view and of a shared page. The device's setting may have changed while the page was away. */
export function useTextSizes() {
  useLayoutEffect(applyTextSize, []);
  useEffect(() => {
    const back = () => document.visibilityState === "visible" && applyTextSize();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
}

/**
 * Two fingers make the page larger while this one is open: what is there to be
 * read. Every other page keeps its size on a phone, and gets it back here.
 *
 * The page's own rule is let go only when two fingers are there. Changed while a
 * page opens, it makes a browser that shows pages smaller than usual forget that
 * on a reload, and the page comes back wider than the screen.
 */
export function useZoom() {
  useEffect(() => {
    const root = document.documentElement;
    const view = document.querySelector<HTMLMetaElement>('meta[name="viewport"]');
    const before = view?.content;
    const fingers = (e: TouchEvent) => {
      if (view && before && e.touches.length > 1) view.content = before.replace(/maximum-scale=[\d.]+/, "maximum-scale=5.0");
    };
    root.classList.add("sv-zoom");
    document.addEventListener("touchstart", fingers, { passive: true });
    return () => {
      document.removeEventListener("touchstart", fingers);
      root.classList.remove("sv-zoom");
      if (view && before && view.content !== before) view.content = before;
    };
  }, []);
}
