import { render } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import Chart from "./Chart";
import { pivotByColor, splitBy } from "./columns";
import { axisText, valueText } from "./format";
import Kpi, { type KpiConfig } from "./Kpi";
import SavedChart from "./SavedChart";
import type { Row } from "./types";
import WidgetChart from "./WidgetChart";

const draw = (type: string, columns: string[], rows: Row[], extra: object = {}) => {
  const { container } = render(<Chart type={type} columns={columns} rows={rows} name="n" print={400} {...extra} />);
  return { box: container, texts: [...container.querySelectorAll("svg text")].map((t) => t.textContent ?? "") };
};

test.each(["pie", "funnel", "treemap"])("the numbers of a %s have the decimals they need, all the same, and hours are no amount of money", (type) => {
  const rows: Row[] = [["Tuesday", 62], ["Monday", 47.5]];
  const said = (extra: object) => [...draw(type, ["day", "n"], rows, extra).box.querySelectorAll("tbody tr")].map((r) => r.children[1].textContent);
  expect(said({ unit: "hours" })).toEqual(["62.0", "47.5"]);
  expect(said({ unit: "kr" })).toEqual(["62.00", "47.50"]);
  expect(said({ unit: "hours", config: { amounts: "whole" } })).toEqual(["62.0", "47.5"]);
});

describe("a waterfall", () => {
  const rows: Row[] = [["Result 2025", 805.6], ["More sales", 300], ["Gross profit", 1105.6], ["Wages", -200], ["Result 2026", 905.6]];
  const said = (rows: Row[], config: object = {}) => [...draw("waterfall", ["what", "n"], rows, { config }).box.querySelectorAll("tbody tr")].map((r) => r.lastElementChild!.textContent);
  test("starts from last year's result, and is added to and not an addition itself", () => {
    expect(said([...rows.slice(0, 2), ...rows.slice(3)])).toEqual(["805.60", "+300.00", "-200.00", "905.60"]);
  });
  test("pauses at a total in the middle, and goes on from there", () => {
    expect(said(rows, { totalBars: ["Gross profit"] })).toEqual(["806", "+300", "1,106", "-200", "906"]);
    // Without a last row that is one, what it comes to is counted from the last total.
    expect(said(rows.slice(2, 4), { totalBars: ["Gross profit"] })).toEqual(["1,106", "-200", "906"]);
  });
  test("counts a first row that is called something else as an addition", () => {
    expect(said([["Sales", 10], ["Wages", -4]])).toEqual(["+10", "-4", "6"]);
  });
});

describe("numbers far from the usual", () => {
  test("a trillion is written short beside a bar, and in full in the table", () => {
    const { box, texts } = draw("hbar", ["who", "amount"], [["a", 123456789012345], ["b", 98765432109876]], { text: 24 });
    expect(texts).toContain("123T");
    expect(box.querySelector("table")!.textContent).toContain("123,456,789,012,345");
  });
  test("a narrow chart of lying bars does not write its numbers over each other", () => {
    const rows: Row[] = [["a", 1900000, 1200000], ["b", 700000, 400000]];
    const at = (width: number) => {
      const own = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(width);
      const { texts } = draw("hbar", ["who", "then", "now"], rows, { y: [1, 2] });
      own.mockRestore();
      return texts.filter((t) => /^[\d.]+[KM]?$/.test(t));
    };
    expect(at(800)).toEqual(["0", "0.5M", "1.0M", "1.5M", "2.0M"]);
    expect(at(130)[0]).toBe("0");
    expect(at(130).length).toBeLessThan(4);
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
  test("a bar towards a goal goes down from zero when there is a loss", () => {
    const bar = (rows: Row[]) => {
      const mark = draw("bullet", ["result"], rows).box.querySelector(".hv-mark")!;
      return ["x", "width"].map((k) => Math.round(Number(mark.getAttribute(k))));
    };
    const [x, width] = bar([[-1500]]);
    expect(width).toBeGreaterThan(200);
    expect(x).toBeGreaterThan(0);
    expect(bar([[1500]])).toEqual([0, width]);
  });
  test("nothing but losses is not the same as no data", () => {
    for (const type of ["pie", "donut", "treemap", "funnel"]) expect(draw(type, ["who", "n"], [["a", -1], ["b", -2]]).box.textContent).toMatch(/None of the numbers is above zero/);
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

describe("number labels as percentages", () => {
  const shares = (type: string, columns: string[], rows: Row[], format = "percent") =>
    draw(type, columns, rows, { config: { showDataLabels: true, dataLabelFormat: format }, print: 700 }).texts.filter((t) => t.includes("%"));

  test("are of all columns where there is one at each place, and of the place where there are several", () => {
    expect(shares("bar", ["who", "n"], [["a", 30], ["b", 50], ["c", 20]])).toEqual(["30%", "50%", "20%"]);
    expect(shares("line", ["who", "n"], [["a", 30], ["b", 50], ["c", 20]], "both")).toEqual(["30 (30%)", "50 (50%)", "20 (20%)"]);
    expect(shares("stacked", ["who", "n", "m"], [["a", 30, 10], ["b", 50, 50]])).toEqual(["75%", "50%", "25%", "50%"]);
  });
});

describe("a currency someone chose", () => {
  const data = {
    columns: ["month", "income", "margin"],
    rows: [
      ["2026-01-01", 12000, 34.5],
      ["2026-02-01", 15000, 36],
    ] as Row[],
    grain: "month",
    series: [
      { name: "income", unit: "kr", panel: 0, mark: "column" as const },
      { name: "margin", unit: "%", panel: 1, mark: "line" as const },
    ],
  };
  const config = { numberFormat: "currency", currency: "EUR", showDataLabels: true };

  test("is that of the amounts and never of the percentage beside them", () => {
    const { container } = render(<WidgetChart type="combo" data={data} config={config} print={700} height={400} />);
    const texts = [...container.querySelectorAll("svg text")].map((t) => t.textContent);
    expect(texts).toContain("income (EUR)");
    expect(texts).toContain("margin (%)");
    expect(texts).toContain("34.5%");
    expect(texts.filter((t) => /€.*%|EUR.*%/.test(t ?? ""))).toEqual([]);
  });

  test("is on lying bars too, whose percentage stands beside", () => {
    const { container } = render(<WidgetChart type="hbar" data={{ ...data, grain: null }} config={config} />);
    expect([...container.querySelectorAll(".hv-bar-value")].map((t) => t.textContent)).toEqual(["income", "€12,000", "€15,000"]);
    expect([...container.querySelectorAll(".hv-bar-aside")].map((t) => t.textContent)).toEqual(["margin", "34.5%", "36.0%"]);
  });
});

test("the numbers on a chart have the decimals someone chose", () => {
  const said = (config: object) => draw("bar", ["who", "n"], [["a", 12345], ["b", 34.5]], { config: { showDataLabels: true, ...config }, print: 700 }).texts;
  expect(said({})).toContain("12.3K");
  expect(said({ decimalPrecision: 2 })).toEqual(expect.arrayContaining(["12,345.00", "34.50"]));
});

describe("the parts of a donut", () => {
  test("say their share where the amount has no room", () => {
    const said = draw("donut", ["who", "n"], [["a", 120000], ["b", 98000], ["c", 45000]], { config: { showDataLabels: true }, print: 240, height: 260 }).texts;
    expect(said.filter((t) => /^\d+%$/.test(t))).toEqual(["46%", "37%", "17%"]);
  });
});

// tests/test_report_charts.py holds the report to the same.
describe("a key figure", () => {
  const said = (columns: string[], row: unknown[]) => render(<Kpi columns={columns} rows={[row as Row]} locale="nb" />).container.querySelector(".hv-kpi-value")!.textContent;
  test("is not the date before it when its number is missing", () => {
    expect(said(["month", "sales"], ["2026-01-01", null])).toBe("\u2013");
    expect(said(["month", "sales"], ["2026-01-01", 5])).toBe("5");
    expect(said(["best", "since"], ["Nord AS", null])).toBe("Nord AS");
  });
  test("that is a percentage moves by points", () => {
    const moved = (columns: string[], row: number[], more: object = {}) =>
      render(<Kpi columns={columns} rows={[row]} locale="en" {...more} />).container.querySelector(".hv-kpi-change")?.textContent;
    expect(moved(["margin", "before"], [39.8, 40.4], { unit: "%" })).toBe("\u25BC -0.6 percentage points");
    expect(moved(["margin", "before"], [0.398, 0.404], { config: { kpiValueFormat: "percent" } })).toBe("\u25BC -0.6 percentage points");
    expect(moved(["margin_pct", "before"], [39.8, 40.4])).toBe("\u25BC -0.6 percentage points");
    // 40% to one and 0.4% to another: how far it moved is not said.
    expect(moved(["margin_pct", "before"], [0.398, 0.404])).toBeUndefined();
    expect(moved(["sales", "before"], [90, 100])).toBe("\u25BC -10%");
    // A pattern that writes per cent says it as well as the choice in the list does.
    expect(moved(["margin", "before"], [0.398, 0.404], { config: { kpiValueFormat: "0.0%" } })).toBe("\u25BC -0.6 percentage points");
    expect(moved(["sales", "before"], [90, 100], { config: { kpiValueFormat: '0" %"' } })).toBe("\u25BC -10%");
  });
  test("moves the way somebody chose", () => {
    const moved = (row: number[], config: KpiConfig) =>
      render(<Kpi columns={["margin", "before"]} rows={[row]} locale="en" config={config} />).container.querySelector(".hv-kpi-change")?.textContent;
    expect(moved([0.398, 0.404], { kpiValueFormat: "percent", kpiChange: "percent" })).toBe("\u25BC -1.5%");
    expect(moved([120, 100], { kpiChange: "difference" })).toBe("\u25B2 +20");
    expect(moved([42, 40], { kpiChange: "points" })).toBe("\u25B2 +2 percentage points");
  });
  test("that is a date is written as one", () => {
    expect(said(["last"], ["2026-01-05"])).toBe("5. jan. 2026");
    expect(said(["last"], ["2026-01-05T14:30:00"])).toBe("5. jan. 2026 14:30");
    expect(said(["last"], ["2026-01-05 00:00:00"])).toBe("5. jan. 2026");
  });
});

test("a long list of lying bars moves closer, then scrolls, and where nobody scrolls says how many there are", () => {
  const rows = Array.from({ length: 40 }, (_, i): Row => [`c${i}`, 100 - i]);
  const high = (n: number, extra: object = {}) => Number(draw("hbar", ["who", "n"], rows.slice(0, n), { height: 200, fill: true, ...extra }).box.querySelector("svg")!.getAttribute("height"));
  expect(high(5)).toBe(200);
  expect(high(12)).toBe(200);
  expect(high(40)).toBeGreaterThan(500);
  expect(high(40, { still: true })).toBe(200);
  const { box } = draw("hbar", ["who", "n"], rows, { height: 200, fill: true, still: true, locale: "nb" });
  expect(box.querySelectorAll("path.hv-mark")).toHaveLength(13);
  expect(box.querySelector(".hv-note")!.textContent).toBe("13 av 40 rader er tegnet.");
});

test("the names beside bubbles that stand together are not written over each other", () => {
  const { box, texts } = draw("bubble", ["city", "a", "b", "c"], [["Molde", 100, 100, 9], ["Oslo", 20, 20, 5], ["Bodø", 20, 20, 4], ["Hamar", 20, 20, 3], ["Tromsø", 20, 20, 2], ["Narvik", 20, 20, 1]]);
  expect(texts).toEqual(expect.arrayContaining(["Molde", "Oslo"]));
  expect(texts).not.toContain("Narvik");
  expect(box.querySelectorAll("circle")).toHaveLength(6);
});

test("a box plot of an answer per grade is about its numbers, and not about the grades", () => {
  const data = { columns: ["rating", "amount"], rows: [["1", 900], ["2", 1100], ["3", 800]] as Row[] };
  const words = (label?: string) => [...render(<WidgetChart type="boxplot" data={{ ...data, label }} name="n" print={400} />).container.querySelectorAll("svg text")].map((t) => t.textContent);
  expect(words("Amount")).toEqual(expect.arrayContaining(["1", "2", "3", "Amount"]));
  expect(words()).toContain("Rating");
});

test("a heat map of an answer has a row per name, and a key to its shades where the numbers have no room", () => {
  const months = Array.from({ length: 24 }, (_, i) => `${2025 + Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}-01`);
  const data = {
    columns: ["month", "Oslo", "Bergen"],
    rows: months.map((m, i) => [m, 100000 + i, i ? 5 : null]) as Row[],
    label: "Amount",
    grain: "month",
    series: ["Oslo", "Bergen"].map((name) => ({ name, unit: null, panel: 0, mark: "column" as const })),
  };
  const { container } = render(<WidgetChart type="heatmap" data={data} name="n" height={200} print={400} />);
  expect(container.querySelectorAll(".hv-cell")).toHaveLength(48);
  expect(container.querySelectorAll(".hv-none")).toHaveLength(1);
  expect([...container.querySelectorAll(".hv-key-name")].map((k) => k.textContent)).toEqual(["5", "100K"]);
  const said = [...container.querySelectorAll("svg text")].map((t) => t.textContent);
  expect(said).toEqual(expect.arrayContaining(["Oslo", "Bergen", "Jan 2025"]));
});

test("a histogram says what it counts and what its numbers are", () => {
  const words = (rows: Row[]) => [...render(<Chart type="histogram" columns={["City", "Amount"]} rows={rows} name="n" print={400} />).container.querySelectorAll("svg text")].map((t) => t.textContent);
  const rows: Row[] = [["Oslo", 900], ["Bergen", 1100], ["Hamar", 800]];
  expect(words(rows)).toEqual(expect.arrayContaining(["Count (City)", "Amount"]));
  expect(words([...rows, ["Oslo", 5]])).toContain("Number of rows");
});

test("points without a number are counted under the chart, and one without a name is called empty", () => {
  const dots = render(<Chart type="scatter" columns={["Rating", "Amount"]} rows={[[1, 5], [null, 9], [3, 7]]} name="n" print={400} />).container;
  expect(dots.querySelectorAll("circle")).toHaveLength(2);
  expect(dots.querySelector(".hv-note")).toHaveTextContent("1 without a number left out.");
  const bubbles = render(<Chart type="bubble" columns={["Name", "A", "B", "C"]} rows={[["2026-01-01", 1, 2, 3], [null, 40, 50, 6]]} name="n" print={400} />).container;
  expect([...bubbles.querySelectorAll(".hv-name")].map((t) => t.textContent)).toContain("empty");
  expect(bubbles.querySelector(".hv-note")).toBeNull();
});
