import { afterEach, describe, it, expect, vi } from "vitest";
import { readFileSync } from "node:fs";
import { renderHook } from "@testing-library/react";
import usePhone, { PHONE_QUERY } from "./usePhone";
import { stubPhone } from "./testPhone";

describe("usePhone", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("follows the width of the window", () => {
    const screen = stubPhone(true);
    const { result } = renderHook(() => usePhone());
    expect(result.current).toBe(true);
    screen.resize(false);
    expect(result.current).toBe(false);
  });

  it("is false where the browser cannot tell", () => {
    vi.stubGlobal("matchMedia", undefined);
    expect(renderHook(() => usePhone()).result.current).toBe(false);
  });

  it("asks for the same width as the stylesheets", () => {
    for (const file of ["src/shell/phone.css", "src/NavRail.jsx"]) {
      expect(readFileSync(file, "utf8")).toContain(`@media ${PHONE_QUERY}`);
    }
  });
});
