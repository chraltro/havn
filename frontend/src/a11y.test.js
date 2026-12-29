// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { inWindow } from "./a11y";

function list([left, right, top = 40, bottom = 140], style = "position: absolute", within) {
  const around = document.body.appendChild(document.createElement("div"));
  const el = around.appendChild(document.createElement("div"));
  el.style.cssText = style;
  el.getBoundingClientRect = () => ({ left, right, top, bottom, width: right - left, height: bottom - top });
  around.style.overflowX = within ? "auto" : "visible";
  if (within) {
    around.getBoundingClientRect = () => ({ left: within[0], right: within[1] });
  }
  inWindow(el);
  return el.style.translate;
}

describe("a list that opens from a button", () => {
  beforeEach(() => Object.defineProperty(document.documentElement, "clientWidth", { value: 820, configurable: true }));
  afterEach(() => { document.body.replaceChildren(); delete document.documentElement.clientWidth; });

  it("is moved inside the window from either edge, and left alone in the middle", () => {
    expect(list([-60, 107])).toBe("68px 0px");
    expect(list([700, 900])).toBe("-88px 0px");
    expect(list([300, 500])).toBe("");
  });

  it("is moved inside what cuts it off, and up where it stands still on the page", () => {
    expect(list([90, 290], "position: absolute", [100, 700])).toBe("18px 0px");
    expect(list([90, 290, 700, 900], "position: fixed", [100, 700])).toBe(`0px ${window.innerHeight - 8 - 900}px`);
  });
});
