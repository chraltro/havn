import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fitScreen, keepScreenFit, leaveZoom } from "./fitScreen";

const RULE = "width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover";
let view: HTMLMetaElement;
let seen: number;
let written: string[];
let follows: boolean;
let resize: () => void;
const replace = vi.fn();
/** The browser changes how much of the page is on the screen, and says so. */
const shows = (width: number) => ((seen = width), resize());
const fingers = (type: string, n: number) => document.dispatchEvent(Object.assign(new Event(type), { touches: Array(n).fill(0) }));
const fits = () => vi.waitFor(() => expect(seen).toBe(473), { timeout: 2500 });
const later = () => new Promise((r) => setTimeout(r, 1200));

/** An iPhone whose browser shows pages at 85 %: 473 wide on a screen of 402, and enlarged by the phone. */
beforeEach(() => {
  seen = 402;
  written = [];
  follows = true;
  sessionStorage.clear();
  replace.mockClear();
  view = document.head.appendChild(Object.assign(document.createElement("meta"), { name: "viewport" }));
  let content = RULE;
  Object.defineProperty(view, "content", {
    configurable: true,
    get: () => content,
    set: (v: string) => {
      written.push(v);
      if (follows && v === RULE && content.includes("minimum-scale=1.1766")) seen = 473;
      content = v;
    },
  });
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("coarse") }));
  vi.stubGlobal("CSS", { supports: () => true });
  vi.stubGlobal("visualViewport", { get width() { return seen; }, addEventListener: (_: string, f: () => void) => (resize = f), removeEventListener: () => (resize = () => {}) });
  vi.stubGlobal("location", { href: "http://havn/simple", replace });
  Object.defineProperty(document.documentElement, "clientWidth", { configurable: true, get: () => 473 });
});

afterEach(() => {
  view.remove();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(document.documentElement, "clientWidth");
});

describe("a page an iPhone has enlarged by itself", () => {
  it("is put back to the width of the screen, with the page's own rule as it was", async () => {
    await fitScreen(true);
    expect(written).toEqual(["width=device-width, initial-scale=1.0, viewport-fit=cover, minimum-scale=1.1766, maximum-scale=5.0", RULE]);
    expect(seen).toBe(473);
    expect(replace).not.toHaveBeenCalled();
  });

  it("is opened again when that did not help, once, and never while somebody uses it", async () => {
    follows = false;
    await fitScreen();
    expect(replace).not.toHaveBeenCalled();
    await fitScreen(true);
    expect(replace).toHaveBeenCalledWith("http://havn/simple");
    await fitScreen(true);
    expect(replace).toHaveBeenCalledTimes(1);
    expect(view.content).toBe(RULE);
  });

  it("is left alone when it fits, on a computer, and when two fingers did it", async () => {
    seen = 473;
    await fitScreen(true);
    seen = 402;
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    await fitScreen(true);
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const stop = keepScreenFit();
    seen = 473;
    fingers("touchstart", 2);
    fingers("touchend", 0);
    shows(402);
    await later();
    expect(written).toEqual([]);
    leaveZoom();
    await vi.waitFor(() => expect(seen).toBe(473));
    stop();
  });

  it("is put back when the phone's Back has made it larger, whatever page it is on", async () => {
    seen = 473;
    const stop = keepScreenFit();
    seen = 402;
    window.dispatchEvent(new PopStateEvent("popstate"));
    await fits();
    // The phone may be later than the step back, and say only that the page has grown.
    shows(402);
    await fits();
    // Or say nothing at all.
    window.dispatchEvent(new PopStateEvent("popstate"));
    await new Promise((r) => setTimeout(r, 600));
    seen = 402;
    await fits();
    stop();
  });

  it("is put back after two fingers that only tried to get out of it", async () => {
    const stop = keepScreenFit();
    fingers("touchstart", 2);
    fingers("touchend", 0);
    await fits();
    stop();
  });

  it("keeps what two fingers did when something closes on a page to be read, and not on another", async () => {
    const stop = keepScreenFit();
    await fits();
    document.documentElement.classList.add("sv-zoom");
    fingers("touchstart", 2);
    shows(402);
    fingers("touchend", 0);
    window.dispatchEvent(new PopStateEvent("popstate"));
    await later();
    expect(seen).toBe(402);
    document.documentElement.classList.remove("sv-zoom");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await fits();
    stop();
  });

  it("waits while a field is written in, and gives up on a phone that will not", async () => {
    seen = 473;
    const stop = keepScreenFit();
    await later();
    const field = document.body.appendChild(document.createElement("input"));
    field.focus();
    shows(402);
    await later();
    expect(seen).toBe(402);
    field.blur();
    await fits();
    field.remove();
    follows = false;
    written = [];
    for (let i = 0; i < 12; i++) {
      shows(402);
      await new Promise((r) => setTimeout(r, 150));
    }
    expect(written.length).toBeLessThanOrEqual(10);
    stop();
  });
});
