import { describe, expect, it } from "vitest";
import type { Tile } from "./dashboards";
import { COLOURS, colourChange, colourNow, colourShown, colourWord, coloured, counted, lookOf } from "./tileLook";

const tile = (over: Partial<Tile>): Tile =>
  ({ id: "w1", source: "answer", size: "small", answer: "a", named: false, form: "bars", forms: ["figure", "bars"], title: "Sales", metric: "revenue", label: "Sales", ...over }) as Tile;

describe("what on a tile can be given a colour by hand", () => {
  it("is every bar, and all of them at once", () => {
    const got = coloured(tile({ bars: [["Cy", 3], ["Bo", 2], [null, 1]] }), "en");
    expect(got).toEqual([
      { of: "revenue", label: "Sales", whole: true },
      { of: "Cy", label: "Cy" },
      { of: "Bo", label: "Bo" },
      { of: "empty", label: "empty" },
    ]);
  });

  it("is the one line of a number over time", () => {
    expect(coloured(tile({ form: "line" }), "en")).toEqual([{ of: "revenue", label: "Sales", whole: false }]);
  });

  it("is each slice of a pie, the others together too, and each number of several", () => {
    const series = [{ name: null, metric: "revenue", unit: null, panel: 0, mark: "slice", rest: false }];
    const pie = { form: "pie", grain: null, rows: [["Cy", 3], ["Bo", 2], [null, 1]], series, names: 5, shown: 2, order: "desc", rest: true };
    expect(coloured(tile({ form: "pie", picture: pie } as Partial<Tile>), "en").map((c) => c.of)).toEqual(["Cy", "Bo", "Other"]);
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

describe("how many names a tile shows", () => {
  const p = { form: "pie", grain: null, rows: [["Cy", 3], ["Bo", 2], [null, 1]], series: [], names: 5, shown: 2, order: "desc", rest: true, adds: true };

  it("is as havn finds best until someone chooses, and says what becomes of the others", () => {
    const pie = { form: "pie", picture: p } as unknown as Partial<Tile>;
    expect(counted(tile(pie), "en")).toEqual({ of: "names", total: 5, along: null, chosen: 0, chosenAlong: 0, rest: "together" });
    expect(counted(tile({ ...pie, chosen: { rows: 2, along: null, rest: "out" } } as Partial<Tile>), "en")).toMatchObject({ chosen: 2, rest: "out" });
  });

  it("has nothing to say about the rest where all of them are there, or where they cannot be added up", () => {
    const bars = { bar_count: 3, bars: [["Cy", 3], ["Bo", 2], ["Al", 1]], adds: true } as unknown as Partial<Tile>;
    expect(counted(tile(bars), "en")).toMatchObject({ of: "names", total: 3, rest: null });
    expect(counted(tile({ ...bars, bar_count: 9 }), "en")?.rest).toBe("out");
    expect(counted(tile({ ...bars, bar_count: 9, adds: false } as Partial<Tile>), "en")?.rest).toBeNull();
  });

  it("is of the rows of a chart with SQL of its own", () => {
    const own = { source: "sql", form: "chart", chart_type: "hbar", result: { columns: ["city", "n"], rows: [["a", 3], ["b", 2], ["c", 1]] } };
    expect(counted(tile(own as unknown as Partial<Tile>), "en")).toMatchObject({ total: 3, chosen: 0, rest: null });
    expect(counted(tile({ ...own, config: { rows: 2, rest: "together" } } as unknown as Partial<Tile>), "en")).toMatchObject({ chosen: 2, rest: "together" });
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

  it("is shown as the chart has it, chosen or not", () => {
    expect(items.map((i) => colourShown(bars, items, i))).toEqual(["var(--havn-accent)", "#336699", COLOURS.red]);
    const pie = tile({ form: "pie", look: {}, picture: { form: "pie", rows: [["Cy", 3], ["Bo", 2], [null, 1]], series: [], names: 5, shown: 2, rest: true } } as unknown as Partial<Tile>);
    const slices = coloured(pie, "en");
    expect(new Set(slices.map((i) => colourShown(pie, slices, i))).size).toBe(3);
    // One colour for all of the chart: the spots are its shades, as the slices are.
    const pink = { ...pie, look: { seriesColors: { revenue: COLOURS.pink } } } as Tile;
    expect(new Set(slices.slice(0, 2).map((i) => colourShown(pink, slices, i).includes(COLOURS.pink)))).toEqual(new Set([true]));
    expect(colourShown({ ...bars, look: { seriesColors: { revenue: COLOURS.pink } } } as Tile, items, items[0])).toBe(COLOURS.pink);
    expect(colourShown({ ...bars, look: { seriesColors: { revenue: COLOURS.pink } } } as Tile, items, items[1])).toBe(COLOURS.pink);
    expect(colourShown(pie, slices, slices[2])).toBe("var(--hv-rest)");
  });

  it("is said with the others as they are, so that one can be taken away", () => {
    expect(colourChange(bars, items, items[0], "green")).toEqual({
      auto: ["colors", "palette"],
      colors: [{ of: "revenue", color: "green" }, { of: "Cy", color: "#336699" }, { of: "Bo", color: "red" }],
    });
    expect(colourChange(bars, items, items[2], "").colors).toEqual([{ of: "Cy", color: "#336699" }]);
  });
});

describe("a chart with SQL of its own", () => {
  const own = tile({ source: "sql", form: "chart", chart_type: "bar", metric: null, config: { seriesColors: { n: "#112233", Gone: "#445566" }, showDataLabels: true }, result: { columns: ["city", "n"], rows: [["Oslo", 3], ["Bergen", 1]], truncated: false } } as unknown as Partial<Tile>);

  it("has the colours the widget editor has: all of its bars, and each of them", () => {
    const items = coloured(own, "en");
    expect(items.map((i) => [i.of, !!i.whole])).toEqual([["n", true], ["Oslo", false], ["Bergen", false]]);
    expect(items.map((i) => colourShown(own, items, i))).toEqual(["#112233", "#112233", "#112233"]);
    const stacked = { ...own, chart_type: "stacked", result: { columns: ["month", "n", "group"], rows: [["2026-01-01", 1, "A"], ["2026-01-01", 2, "B"], ["2026-02-01", 2, "A"], ["2026-02-01", 2, "B"]], truncated: false } } as unknown as Tile;
    expect(coloured(stacked, "en").map((i) => i.of)).toEqual(["A", "B"]);
  });

  it("says only the colour that is changed, so that those of names not on the page stay", () => {
    const items = coloured(own, "en");
    expect(colourChange(own, items, items[1], "red")).toEqual({ colors: [{ of: "Oslo", color: "red" }] });
    expect(colourNow(lookOf(own), items[0])).toBe("#112233");
  });
});
