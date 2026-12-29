import { describe, expect, it } from "vitest";
import { colorsOf, inkOn } from "./style";
import type { ChartConfig } from "./types";

const colors = (config: ChartConfig, names: string[]) => [...colorsOf(config, new Map(), names).values()];

describe("the colours of several series", () => {
  it("never gives two of them the same one", () => {
    const names = ["I år", "I fjor", "Budsjett"];
    const own = colors({}, names);
    // This year is asked for in the colour last year would have had.
    const got = colorsOf({ seriesColors: { "I år": own[1] } }, new Map(), names);
    expect(got.get("I år")).toBe(own[1]);
    expect(new Set(got.values()).size).toBe(3);
  });

  it("are shades of the one that was asked for", () => {
    const got = colors({ palette: ["var(--hv-7)"] }, ["A", "B", "C", "D"]);
    expect(new Set(got).size).toBe(4);
    expect(got.every((c) => c.includes("var(--hv-7)"))).toBe(true);
    expect(got.map(inkOn).every(Boolean)).toBe(true);
  });

  it("come again darker and lighter when fewer were listed than there are series", () => {
    const got = colors({ palette: ["#800020", "#d8528f"] }, ["A", "B", "C", "D", "E", "F"]);
    expect(got.slice(0, 2)).toEqual(["#800020", "#d8528f"]);
    expect(new Set(got).size).toBe(6);
    expect(got.every((c, i) => c.includes(["#800020", "#d8528f"][i % 2]))).toBe(true);
    // The colours of the page's look were not chosen for this chart.
    expect(colors({ palette: ["#800020", "#d8528f"], branded: true }, ["A", "B", "C"])[2]).toBe("var(--hv-3)");
  });

  it("are the asked one alone when there is one series", () => {
    expect(colors({ palette: ["var(--hv-7)"] }, ["A"])).toEqual(["var(--hv-7)"]);
  });
});
