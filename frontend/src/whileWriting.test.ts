import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keepWritingInView } from "./whileWriting";

const box = (el: Element, top: number, bottom: number) =>
  vi.spyOn(el, "getBoundingClientRect").mockReturnValue({ top, bottom, height: bottom - top } as DOMRect);
const writing = () => document.documentElement.hasAttribute("data-writing");

describe("while somebody writes on a phone", () => {
  let stop: () => void;
  let moved: ReturnType<typeof vi.fn>;
  const pointer = (coarse: boolean) => vi.stubGlobal("matchMedia", (q: string) => ({ matches: coarse && q === "(pointer: coarse)" }));
  beforeEach(() => {
    vi.useFakeTimers();
    pointer(true);
    moved = vi.fn();
    vi.stubGlobal("scrollBy", moved);
    vi.stubGlobal("innerHeight", 380);
    stop = keepWritingInView();
    document.body.innerHTML = `
      <header class="sv-top"></header>
      <form id="step"><input id="name" /><input id="tick" type="checkbox" /></form>
      <form class="sv-ask-row"><textarea id="ask"></textarea><button>Send</button></form>
      <div class="sv-bar"><button form="step">Continue</button></div>`;
    box(document.querySelector(".sv-top")!, 0, 56);
    box(document.querySelector(".sv-bar")!, 310, 380);
  });
  afterEach(() => {
    stop();
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });
  const at = (id: string) => document.getElementById(id)!;

  it("the bar leaves, and the field comes clear with the button that sends it", () => {
    box(document.querySelector(".sv-ask-row")!, 320, 400);
    at("ask").focus();
    vi.advanceTimersByTime(50);
    expect(writing()).toBe(true);
    // 400 is brought up to 16 above the edge of the screen.
    expect(moved).toHaveBeenCalledWith(0, 36);
  });

  it("the bar comes back a moment after the last press", () => {
    at("ask").focus();
    at("ask").blur();
    expect(writing()).toBe(true);
    vi.advanceTimersByTime(300);
    expect(writing()).toBe(false);
  });

  it("the bar stays for the field its own button sends, which then stands clear of it", () => {
    box(at("name"), 290, 340);
    at("name").focus();
    vi.advanceTimersByTime(50);
    expect(writing()).toBe(false);
    expect(moved).toHaveBeenCalledWith(0, 46);
  });

  it("a field behind the top line comes down, and one in full view stays", () => {
    const seen = box(at("name"), 20, 70);
    at("name").focus();
    vi.advanceTimersByTime(50);
    expect(moved).toHaveBeenCalledWith(0, -52);
    moved.mockClear();
    seen.mockReturnValue({ top: 100, bottom: 150, height: 50 } as DOMRect);
    vi.advanceTimersByTime(1000);
    expect(moved).not.toHaveBeenCalled();
  });

  it("nothing happens with a mouse, or for a box to tick", () => {
    at("tick").focus();
    pointer(false);
    at("ask").focus();
    vi.advanceTimersByTime(1000);
    expect(writing()).toBe(false);
    expect(moved).not.toHaveBeenCalled();
  });
});
