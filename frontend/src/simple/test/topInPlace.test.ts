import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keepTopInPlace, topInPlace } from "../topInPlace";

const frame = () => new Promise((done) => requestAnimationFrame(done));
const pointer = (coarse: boolean) => vi.stubGlobal("matchMedia", (query: string) => ({ matches: coarse && query === "(pointer: coarse)" }));
const at = (y: number) => Object.defineProperty(window, "scrollY", { value: y, configurable: true });

describe("the top of the page on a phone", () => {
  let scrolled: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    scrolled = vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    pointer(true);
    at(0);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("is put back by a scroll there and back, and the page keeps its height", async () => {
    topInPlace();
    expect(document.documentElement.style.minHeight).toBe(`${window.innerHeight + 2}px`);
    await frame();
    expect(scrolled.mock.calls).toEqual([[0, 1], [0, 0]]);
    expect(document.documentElement.style.minHeight).toBe("");
  });

  it("is left alone with a mouse, further down the page and while somebody writes", () => {
    pointer(false);
    topInPlace();
    pointer(true);
    at(300);
    topInPlace();
    at(0);
    document.body.innerHTML = "<input />";
    document.querySelector("input")!.focus();
    topInPlace();
    expect(scrolled).not.toHaveBeenCalled();
  });

  it("is put back when the keyboard has closed", () => {
    vi.useFakeTimers();
    const stop = keepTopInPlace();
    document.body.innerHTML = "<input />";
    const field = document.querySelector("input")!;
    field.focus();
    field.blur();
    vi.advanceTimersByTime(400);
    expect(scrolled).toHaveBeenCalledWith(0, 1);
    stop();
  });
});
