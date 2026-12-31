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

  /** The phone moves the page up when its spinner goes away, and the page hears nothing of it. */
  const phone = (spinnerGone: number, room: number) => {
    let up = 0;
    scrolled.mockImplementation(((_x: number, y: number) => {
      up = y;
      at(Math.min(y, room));
    }) as never);
    setTimeout(() => {
      up += 60;
      at(Math.min(up, room));
    }, spinnerGone);
    return () => up;
  };

  it.each([100, 700, 2000, 3900])("is put back after a pull to refresh whose spinner leaves after %i ms", (gone) => {
    for (const room of [0, 80]) {
      vi.useFakeTimers();
      at(0);
      const up = phone(gone, room);
      // No load event comes: the page had loaded before this started.
      const stop = keepTopInPlace();
      vi.advanceTimersByTime(gone + 1);
      expect(up()).toBe(60);
      vi.advanceTimersByTime(7000);
      expect(up()).toBe(0);
      stop();
      vi.useRealTimers();
    }
  });

  it("is left where a finger has moved it after loading, and where a long page was", () => {
    vi.useFakeTimers();
    let stop = keepTopInPlace();
    document.dispatchEvent(new Event("touchmove"));
    at(60);
    vi.advanceTimersByTime(7000);
    stop();
    stop = keepTopInPlace();
    at(300);
    vi.advanceTimersByTime(7000);
    stop();
    expect(scrolled).not.toHaveBeenCalled();
  });
});
