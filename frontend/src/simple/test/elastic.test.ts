import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { atEnd, give, scrollerOf, takeHold } from "../elastic";
import { pullToLoad } from "../pullToLoad";

const high = (el: Element, content: number, seen: number, at = 0) => {
  Object.defineProperty(el, "scrollHeight", { value: content, configurable: true });
  Object.defineProperty(el, "clientHeight", { value: seen, configurable: true });
  el.scrollTop = at;
};
const list = () => document.querySelector<HTMLElement>("#list")!;
const row = () => document.querySelector<HTMLElement>("#row")!;
const move = (what: string, y: number | null) =>
  row().dispatchEvent(Object.assign(new Event(what, { bubbles: true, cancelable: true }), { touches: y === null ? [] : [{ clientX: 100, clientY: y }] }));

beforeEach(() => {
  document.body.innerHTML = '<main><div id="list" style="overflow-y: auto; padding-bottom: 20px"><p id="row">a</p></div></main>';
  vi.useFakeTimers();
  vi.stubGlobal("scrollY", 0);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the ends of what is scrolled", () => {
  it("give less the further they are pulled", () => {
    expect(give(20)).toBeGreaterThan(8);
    expect(give(200)).toBeLessThan(give(100) * 2);
    expect(give(5000)).toBeLessThan(90);
    expect(give(-60)).toBe(-give(60));
  });

  it("are those of the nearest list that scrolls", () => {
    high(list(), 300, 100);
    expect(scrollerOf(row())).toBe(list());
    expect(atEnd(list())).toBe(false);
    list().scrollTop = 200;
    expect(atEnd(list())).toBe(true);
    high(list(), 100, 100);
    expect(scrollerOf(row())).toBeNull();
  });

  it("go back to what they were", () => {
    high(list(), 300, 100);
    const down = takeHold(list());
    down.to(80);
    expect(row().style.top).toBe(`${give(80)}px`);
    down.letGo();
    vi.advanceTimersByTime(600);
    expect(row().getAttribute("style") || "").toBe("");
    const up = takeHold(list());
    up.to(-80);
    expect(parseFloat(list().style.paddingBottom)).toBeCloseTo(20 + give(80));
    up.letGo();
    vi.advanceTimersByTime(600);
    expect(list().style.paddingBottom).toBe("20px");
  });

  it("are not left crooked by a pull that begins before the last is back", () => {
    vi.stubGlobal("CSS", { supports: () => true });
    Object.defineProperty(navigator, "maxTouchPoints", { value: 5, configurable: true });
    const load = vi.fn();
    high(list(), 300, 100);
    const stop = pullToLoad(load);
    for (const _ of [1, 2]) {
      move("touchstart", 100);
      move("touchmove", 150);
      expect(row().style.position).toBe("relative");
      move("touchend", null);
      vi.advanceTimersByTime(50);
    }
    vi.advanceTimersByTime(600);
    expect(row().getAttribute("style") || "").toBe("");
    high(list(), 300, 100, 200);
    move("touchstart", 200);
    move("touchmove", 100);
    expect(parseFloat(list().style.paddingBottom)).toBeGreaterThan(20);
    expect(document.querySelector(".hv-pull")).toBeNull();
    stop();
    expect(list().style.paddingBottom).toBe("20px");
    expect(load).not.toHaveBeenCalled();
  });
});
