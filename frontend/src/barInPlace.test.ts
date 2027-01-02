import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keepBarInPlace } from "./barInPlace";

/** Where the phone has put the lower edge, and how much of the page is seen. */
let edge: number;
let height: number;
let bar: HTMLElement;
let stop: () => void;
const moved = () => parseFloat(document.documentElement.style.getPropertyValue("--havn-drop")) || 0;
const back = () => window.dispatchEvent(new PopStateEvent("popstate"));

beforeEach(() => {
  vi.useFakeTimers();
  edge = height = 800;
  bar = document.body.appendChild(Object.assign(document.createElement("div"), { className: "hb-foot" }));
  bar.getBoundingClientRect = () => ({ bottom: edge + moved(), height: 65 }) as DOMRect;
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  vi.stubGlobal("visualViewport", Object.assign(new EventTarget(), { width: 390, offsetTop: 0 }));
  Object.defineProperty(window.visualViewport, "height", { get: () => height });
  Object.defineProperty(document.documentElement, "clientWidth", { configurable: true, get: () => 390 });
  stop = keepBarInPlace();
});

afterEach(() => {
  stop();
  bar.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(document.documentElement, "clientWidth");
});

describe("a bar the phone has left hanging", () => {
  it("goes to the lower edge after a step back, also when the phone is late", () => {
    back();
    vi.advanceTimersByTime(1000);
    expect(moved()).toBe(0);
    edge = 640;
    vi.advanceTimersByTime(1000);
    expect(moved()).toBe(160);
  });

  it("is let go as soon as the phone has put it right, without a word", () => {
    edge = 640;
    back();
    vi.advanceTimersByTime(100);
    expect(moved()).toBe(160);
    edge = 800;
    vi.advanceTimersByTime(4000);
    expect(moved()).toBe(0);
  });

  it("is left alone while somebody writes: the keyboard is there", () => {
    const field = document.body.appendChild(document.createElement("input"));
    field.focus();
    edge = 640;
    back();
    vi.advanceTimersByTime(4000);
    expect(moved()).toBe(0);
    field.remove();
    edge = 800;
    height = 460;
    back();
    vi.advanceTimersByTime(4000);
    expect(moved()).toBe(0);
  });
});
