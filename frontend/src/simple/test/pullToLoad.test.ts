import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pullToLoad } from "../pullToLoad";

const load = vi.fn();
let stop = () => {};
const phone = (is: boolean) => {
  vi.stubGlobal("CSS", { supports: (name: string) => is && name === "-webkit-touch-callout" });
  Object.defineProperty(navigator, "maxTouchPoints", { value: 5, configurable: true });
};
const touch = (what: string, y: number | null, x = 100, on: Element = document.body, cancelable = true) => {
  const e = Object.assign(new Event(what, { bubbles: true, cancelable }), { touches: y === null ? [] : [{ clientX: x, clientY: y }] });
  on.dispatchEvent(e);
  return e.defaultPrevented;
};
const pull = (to: number, on?: Element) => {
  touch("touchstart", 100, 100, on);
  touch("touchmove", 110, 100, on);
  const ours = touch("touchmove", 100 + to, 100, on);
  touch("touchend", null, 100, on);
  return ours;
};
const ring = () => document.querySelector(".hv-pull");

beforeEach(() => {
  load.mockReset();
  document.body.innerHTML = "<main><p>Text</p></main>";
  vi.stubGlobal("scrollY", 0);
  phone(true);
  stop = pullToLoad(load);
});
afterEach(() => {
  stop();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("pulling the page down", () => {
  it("loads it again, without the browser's own spinner", () => {
    expect(document.documentElement.style.overscrollBehaviorY).toBe("none");
    expect(pull(130)).toBe(true);
    expect(load).toHaveBeenCalledTimes(1);
    expect(ring()!.hasAttribute("data-loading")).toBe(true);
    pull(130);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("does nothing when it is let go early, or pushed back up", () => {
    pull(60);
    touch("touchstart", 100);
    touch("touchmove", 110);
    touch("touchmove", 250);
    expect(ring()!.hasAttribute("data-enough")).toBe(true);
    expect(touch("touchmove", 105)).toBe(true);
    touch("touchend", null);
    expect(load).not.toHaveBeenCalled();
    expect(ring()).toBeNull();
  });

  it("leaves scrolling, swiping and marking text alone", () => {
    touch("touchstart", 300);
    expect(touch("touchmove", 280)).toBe(false);
    expect(touch("touchmove", 500)).toBe(false);
    touch("touchend", null);
    touch("touchstart", 100);
    expect(touch("touchmove", 105, 140)).toBe(false);
    touch("touchend", null);
    vi.stubGlobal("scrollY", 40);
    expect(pull(150)).toBe(false);
    vi.stubGlobal("scrollY", 0);
    vi.useFakeTimers({ toFake: ["performance"] });
    touch("touchstart", 100);
    vi.advanceTimersByTime(900);
    expect(touch("touchmove", 240)).toBe(false);
    touch("touchend", null);
    expect(load).not.toHaveBeenCalled();
  });

  it.each([
    ["a list scrolled down", '<div id="x"><p>a</p></div>', (el: Element) => (el.scrollTop = 30)],
    ["what is dragged", '<div id="x" style="touch-action: none"></div>', () => {}],
    ["a dialog", '<div role="dialog"><p id="x">a</p></div>', () => {}],
    ["a slider", '<input id="x" type="range">', () => {}],
    ["a field somebody writes in", '<input id="x">', (el: Element) => (el as HTMLElement).focus()],
  ])("leaves %s alone", (_name, html, then) => {
    document.body.innerHTML = html;
    const el = document.querySelector("#x")!;
    then(el);
    expect(pull(150, el)).toBe(false);
    expect(load).not.toHaveBeenCalled();
  });

  it("can begin on a field nobody writes in", () => {
    document.body.innerHTML = '<input id="x">';
    pull(130, document.querySelector("#x")!);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("is ready again for somebody who stayed on the page", () => {
    vi.useFakeTimers();
    pull(130);
    vi.advanceTimersByTime(8000);
    expect(ring()).toBeNull();
    pull(130);
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("is only for the browsers that need it", () => {
    stop();
    expect(document.documentElement.style.overscrollBehaviorY).toBe("");
    phone(false);
    stop = pullToLoad(load);
    expect(document.documentElement.style.overscrollBehaviorY).toBe("");
    pull(150);
    expect(load).not.toHaveBeenCalled();
  });
});
