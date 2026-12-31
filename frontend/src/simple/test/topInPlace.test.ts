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

  /** The phone moves the page up when its spinner goes away. `deaf` is how many scrolls it does not carry out. */
  const phone = (by: number, deaf = 0) => {
    const go = (y: number) => {
      at(y);
      window.dispatchEvent(new Event("scroll"));
    };
    scrolled.mockImplementation(((_x: number, y: number) => {
      if (window.scrollY > 1 && deaf-- > 0) return;
      go(y);
    }) as never);
    return { go, slips: () => [0.2, 0.6, 1].forEach((part) => go(by * part)) };
  };
  const finger = (what: string, touches: number) =>
    document.dispatchEvent(Object.assign(new Event(what), { touches: Array(touches).fill({}) }));
  const wide = (inner: number, screen: number) => {
    vi.stubGlobal("innerWidth", inner);
    vi.stubGlobal("innerHeight", inner * 1.8);
    vi.stubGlobal("screen", { width: screen, height: screen * 2.17 });
  };
  const started = () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance", "requestAnimationFrame"] });
    return keepTopInPlace();
  };

  it.each([
    [100, 402, 402],
    [2000, 473, 402],
    // A browser that says the screen is as wide as the page.
    [12000, 473, 473],
  ])("is put back after a pull to refresh whose spinner leaves after %i ms, %i wide on a screen of %i", (after, inner, screen) => {
    wide(inner, screen);
    const stop = started();
    const { slips } = phone((60 * inner) / 402);
    // The finger that pulled is often still there, and touches the new page.
    finger("touchstart", 1);
    finger("touchend", 0);
    vi.advanceTimersByTime(after + 400);
    slips();
    expect(window.scrollY).toBeGreaterThan(50);
    vi.advanceTimersByTime(200);
    expect(window.scrollY).toBe(0);
    stop();
  });

  it("is put back when the browser does not listen the first times", () => {
    wide(473, 402);
    const stop = started();
    phone((60 * 473) / 402, 3).slips();
    vi.advanceTimersByTime(2000);
    expect(window.scrollY).toBe(0);
    stop();
  });

  it("leaves a page where a finger took it, and one that stands anywhere else", () => {
    wide(402, 402);
    const stop = started();
    const { go } = phone(60);
    finger("touchstart", 1);
    finger("touchmove", 1);
    go(20);
    finger("touchend", 0);
    go(60);
    vi.advanceTimersByTime(8000);
    expect(window.scrollY).toBe(60);
    go(0);
    vi.advanceTimersByTime(1100);
    go(130);
    vi.advanceTimersByTime(8000);
    expect(window.scrollY).toBe(130);
    stop();
  });

  it("is put back when somebody taps the page as it moves", () => {
    wide(473, 402);
    const stop = started();
    const { slips } = phone((60 * 473) / 402);
    finger("touchstart", 1);
    slips();
    vi.advanceTimersByTime(1000);
    finger("touchend", 0);
    vi.advanceTimersByTime(200);
    expect(window.scrollY).toBe(0);
    stop();
  });

  it("lets the spinner hold the page down", () => {
    const stop = started();
    at(-71);
    vi.advanceTimersByTime(8000);
    expect(scrolled).not.toHaveBeenCalled();
    stop();
  });

  it("gives the page as much to scroll as the spinner takes", () => {
    wide(473, 402);
    const stop = started();
    expect(document.documentElement.style.getPropertyValue("--spinner")).toBe("83px");
    stop();
  });
});
