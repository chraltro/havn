import { afterAll, describe, expect, it } from "vitest";
import { TYPE_BOOL, TYPE_DATE, TYPE_NUMBER } from "./columnTypes";

// West of Greenwich, where midnight there is the evening before.
const was = process.env.TZ;
process.env.TZ = "America/New_York";
const { columnStyle, formatCell, missingText, reportStyle } = await import("./cells");

const column = (values, type) => values.map((v) => formatCell(v, type, columnStyle(values, type)));

describe("the cells of a column", () => {
  afterAll(() => { process.env.TZ = was; });

  it("show the day that is stored, wherever it is read", () => {
    expect(column(["2026-12-01"], TYPE_DATE)[0]).toMatch(/Dec 1, 2026/);
    expect(formatCell("2026-12-01", TYPE_DATE)).toMatch(/Dec 1, 2026/);
  });

  it("have no clock when every one is midnight", () => {
    expect(column(["2026-12-01T00:00:00", "2026-12-02 00:00:00"], TYPE_DATE)).toEqual(["Dec 1, 2026", "Dec 2, 2026"]);
    expect(column(["2026-12-01T00:00:00", "2026-12-02T13:30:00"], TYPE_DATE)[0]).toMatch(/12:00/);
  });

  it("have the same decimals", () => {
    expect(column([1341827.7, 1230111.78, null, 5], TYPE_NUMBER)).toEqual(["1,341,827.70", "1,230,111.78", null, "5.00"]);
    expect(column([3, 4], TYPE_NUMBER)).toEqual(["3", "4"]);
    expect(column([0.12345, 2], TYPE_NUMBER)).toEqual(["0.12345", "2"]);
  });

  it("say yes, no and empty in a report, as the charts do", () => {
    expect([true, "false", null].map((v) => formatCell(v, TYPE_BOOL, reportStyle([true], TYPE_BOOL)))).toEqual(["Yes", "No", null]);
    expect([missingText([TYPE_BOOL, TYPE_NUMBER], 0), missingText([TYPE_BOOL, TYPE_NUMBER], 1), missingText(["text"], 0)]).toEqual(["empty", "\u2013", "\u2013"]);
  });

  it("keep every digit of a number that came as text", () => {
    expect(formatCell("90071992547409931.25", TYPE_NUMBER)).toBe("90,071,992,547,409,931.25");
    expect(formatCell("", TYPE_NUMBER)).toBe("");
  });
});
