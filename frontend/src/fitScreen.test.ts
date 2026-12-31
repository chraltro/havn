import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fitScreen, keepScreenFit, leaveZoom } from "./fitScreen";

const RULE = "width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover";
let view: HTMLMetaElement;
let seen: number;
let written: string[];
let follows: boolean;
const replace = vi.fn();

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
  vi.stubGlobal("visualViewport", { get width() { return seen; } });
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
    const touch = new Event("touchstart");
    Object.assign(touch, { touches: [1, 2] });
    document.dispatchEvent(touch);
    await fitScreen(true);
    expect(written).toEqual([]);
    leaveZoom();
    await vi.waitFor(() => expect(seen).toBe(473));
    stop();
  });
});
