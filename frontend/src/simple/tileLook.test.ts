import { describe, expect, it } from "vitest";
import type { Tile } from "./dashboards";
import { COLOURS, colourChange, colourNow, colourWord, coloured } from "./tileLook";

const tile = (over: Partial<Tile>): Tile =>
  ({ id: "w1", source: "answer", size: "small", answer: "a", named: false, form: "bars", forms: ["figure", "bars"], title: "Sales", metric: "revenue", label: "Sales", ...over }) as Tile;

describe("what on a tile can be given a colour by hand", () => {
  it("is every bar, and all of them at once", () => {
    const got = coloured(tile({ bars: [["Cy", 3], ["Bo", 2], [null, 1]] }), "en");
    expect(got).toEqual([
      { of: "revenue", label: "Sales", whole: true },
      { of: "Cy", label: "Cy" },
      { of: "Bo", label: "Bo" },
    ]);
  });

  it("is the one line of a number over time", () => {
    expect(coloured(tile({ form: "line" }), "en")).toEqual([{ of: "revenue", label: "Sales", whole: false }]);
  });

  it("is each slice of a pie but the rest, and each number of several", () => {
    const series = [{ name: null, metric: "revenue", unit: null, panel: 0, mark: "slice", rest: false }];
    const pie = { form: "pie", grain: null, rows: [["Cy", 3], ["Bo", 2], [null, 1]], series, names: 5, shown: 2, order: "desc", rest: true };
    expect(coloured(tile({ form: "pie", picture: pie } as Partial<Tile>), "en").map((c) => c.of)).toEqual(["Cy", "Bo"]);
    const both = { ...pie, form: "line", rest: false, series: [{ ...series[0], mark: "line", label: "Sales" }, { ...series[0], metric: "cost", mark: "line", label: "Cost" }] };
    expect(coloured(tile({ form: "line", picture: both } as Partial<Tile>), "en")).toEqual([
      { of: "revenue", label: "Sales" },
      { of: "cost", label: "Cost" },
    ]);
  });

  it("is nothing on a figure, a table, or a tile with SQL of its own", () => {
    for (const over of [{ form: "figure" }, { form: "table" }, { source: "sql", form: "chart" }] as Partial<Tile>[])
      expect(coloured(tile(over), "en")).toEqual([]);
  });
});

describe("a colour chosen by hand", () => {
  const bars = tile({ bars: [["Cy", 3], ["Bo", 2]], look: { seriesColors: { Bo: COLOURS.red, Cy: "#336699" } } });
  const items = coloured(bars, "en");

  it("is read back by its name, or as it is when the engineer view set it", () => {
    expect(colourWord(COLOURS.grey)).toBe("grey");
    expect(items.map((i) => colourNow(bars.look, i))).toEqual(["", "#336699", "red"]);
    expect(colourNow({ palette: ["var(--hv-3)"] }, items[0])).toBe("blue");
  });

  it("is said with the others as they are, so that one can be taken away", () => {
    expect(colourChange(bars, items, items[0], "green")).toEqual({
      auto: ["colors", "palette"],
      colors: [{ of: "revenue", color: "green" }, { of: "Cy", color: "#336699" }, { of: "Bo", color: "red" }],
    });
    expect(colourChange(bars, items, items[2], "").colors).toEqual([{ of: "Cy", color: "#336699" }]);
  });
});
