import { render } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import Chart from "./Chart";
import { pivotByColor, splitBy } from "./columns";
import { axisText, valueText } from "./format";
import SavedChart from "./SavedChart";
import type { Row } from "./types";

const draw = (type: string, columns: string[], rows: Row[], extra: object = {}) => {
  const { container } = render(<Chart type={type} columns={columns} rows={rows} name="n" print={400} {...extra} />);
  return { box: container, texts: [...container.querySelectorAll("svg text")].map((t) => t.textContent ?? "") };
};

describe("numbers far from the usual", () => {
  test("a trillion is written short beside a bar, and in full in the table", () => {
    const { box, texts } = draw("hbar", ["who", "amount"], [["a", 123456789012345], ["b", 98765432109876]], { text: 24 });
    expect(texts).toContain("123T");
    expect(box.querySelector("table")!.textContent).toContain("123,456,789,012,345");
  });
  test("a millionth is not nothing", () => {
    expect(valueText("en", 0.0000023)).toBe("2.3E-6");
    expect(valueText("en", 0.0012)).toBe("0.0012");
    expect(axisText("en", 0.0000004, 0.0000002)).toBe("4E-7");
    expect(axisText("en", 0, 0.0000002)).toBe("0");
  });
  test("what a sum of floats leaves behind is nothing", () => {
    expect(valueText("en", 0.1 + 0.2 - 0.3)).toBe("0");
    expect(axisText("en", 5e-17)).toBe("0");
  });
  test("a loss is no progress towards a profit", () => {
    expect(draw("progress", ["result", "goal"], [[-750, 1000]]).texts).toContain("-75%");
    expect(draw("progress", ["result", "goal"], [[-750, 1000]]).box.querySelector(".hv-mark")).toBeNull();
    expect(draw("progress", ["cost", "budget"], [[-750, -1000]]).texts).toContain("75%");
  });
  test("a goal is reached when it is, and not a little before", () => {
    expect(draw("progress", ["result", "goal"], [[998, 1000]]).texts).toContain("99%");
    expect(draw("progress", ["result", "goal"], [[1000, 1000]]).texts).toContain("100%");
    expect(draw("progress", ["result", "goal"], [[1, 1000]]).texts).toContain("<1%");
  });
});

describe("nothing at all", () => {
  test("shares of nothing are still read from nought to a hundred", () => {
    expect(draw("stacked100", ["m", "a"], [["x", 0], ["y", 0]]).texts).toEqual(expect.arrayContaining(["0%", "100%"]));
  });
  test("a gauge of a share goes to one", () => {
    expect(draw("gauge", ["rate"], [[0.42]]).texts).toContain("1");
    expect(draw("gauge", ["rate"], [[42]]).texts).toContain("100");
  });
});

describe("more or fewer rows than a chart is made for", () => {
  test("one row of a stacked area is a column", () => {
    expect(draw("stacked_area", ["m", "a", "b"], [["2026-01-01", 1, 2]]).box.querySelectorAll(".hv-mark")).toHaveLength(2);
  });
  test("a funnel draws the steps it has room for and says so", () => {
    const rows = Array.from({ length: 200 }, (_, i) => [`s${i}`, 200 - i] as Row);
    const { box } = draw("funnel", ["step", "n"], rows);
    expect(box.querySelectorAll(".hv-mark").length).toBeLessThan(20);
    expect(box.textContent).toMatch(/\d+ of 200 rows are drawn/);
  });
  test("rows with the same name are one slice", () => {
    expect(draw("pie", ["who", "n"], [["a", 1], ["b", 2], ["a", 3]]).box.querySelectorAll(".hv-slice")).toHaveLength(2);
  });
  test("a slice per month of a year, and no two alike", () => {
    const rows = Array.from({ length: 12 }, (_, i) => [`2026-${String(i + 1).padStart(2, "0")}-01`, i + 1] as Row);
    const slices = [...draw("donut", ["m", "n"], rows).box.querySelectorAll<SVGElement>(".hv-slice")].map((s) => s.style.getPropertyValue("--hv-c"));
    expect(new Set(slices).size).toBe(12);
  });
  test("a sankey names months as months", () => {
    expect(draw("sankey", ["m", "to", "n"], [["2026-01-01", "x", 1], ["2026-02-01", "y", 2]]).texts).toContain("January 2026");
  });
});

describe("a row per place and name", () => {
  const columns = ["month", "region", "amount"];
  const rows: Row[] = [
    ["2026-01-01", "north", 1],
    ["2026-02-01", "north", 2],
    ["2026-01-01", "south", 3],
    ["2026-03-01", "south", 4],
  ];
  test("becomes a line per name", () => {
    const { container } = render(<SavedChart type="line" columns={columns} rows={rows} name="n" print={400} />);
    expect(container.querySelectorAll(".hv-keys li")).toHaveLength(2);
  });
  test("stays as it is where it can be read in other ways", () => {
    expect(splitBy("line", columns, rows.slice(0, 2))).toBeNull();
    expect(splitBy("line", columns, [...rows, rows[0]])).toBeNull();
    expect(splitBy("pie", columns, rows)).toBeNull();
    expect(splitBy("line", [...columns, "cost"], rows.map((r) => [...r, 1]))).toBeNull();
  });
  test("has its dates in order whichever name they came with", () => {
    const back = [rows[0], rows[1], ["2025-12-01", "south", 9] as Row];
    expect(pivotByColor(columns, back, { x: "month", y: "amount", color: "region" })!.rows.map((r) => r[0])).toEqual(["2025-12-01", "2026-01-01", "2026-02-01"]);
  });
});
