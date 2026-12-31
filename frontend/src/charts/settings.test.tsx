import { cleanup, render } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { fakeMap } from "../test/places";
import { analyzeColumns } from "./columns";
import { coloured, rolesOf, uses, type Setting } from "./settings";
import { CHART_TYPES, type Row } from "./types";
import SavedChart, { type SavedConfig } from "./SavedChart";
import WidgetChart from "./WidgetChart";

vi.mock("./geo", async (whole) => ({ ...(await whole<typeof import("./geo")>()), useMapOf: fakeMap }));

const months = Array.from({ length: 8 }, (_, i) => `2026-0${i + 1}-01`);
const ANSWERS: [string[], Row[]][] = [
  [["month", "a", "b"], months.map((m, i) => [m, i === 5 ? null : 1200 + i * 100.5, 1300 + (i % 4) * 90.25])],
  [["month", "a"], months.map((m, i) => [m, i === 5 ? null : 1200.5 + i * 100])],
  [["who", "a", "b", "c"], ["x", "y", "z", "w"].map((n, i) => [n, i === 1 ? null : 1500.5 + i * 700, 900 + i * 300, 1700 - i * 200])],
  [["who", "a"], ["x", "y", "z"].map((n, i) => [n, i === 1 ? null : 1500.5 + i * 700])],
  [["who", "where", "a"], ["x", "y", "z"].flatMap((n, i) => ["p", "q"].map((q, j) => [n, q, i === 1 && j ? null : 1500.5 + i * 700 + j * 90]))],
  [["a", "b", "c"], [3, 1, 4, 1, 5, 9, 2, 6].map((v, i) => [i === 3 ? null : 1200 + v * 100.5, 1300 + i * 100, 10 + v])],
];

const labels = { showDataLabels: true };
/** Settings to try, and what the chart is compared with where that is not one without settings. */
const TRIED: Record<Setting | "textSize" | "currency", [SavedConfig, SavedConfig?][]> = {
  textSize: [[{ textSize: "large" }]],
  currency: [
    [{ numberFormat: "currency", currency: "EUR" }],
    [
      { ...labels, dataLabelFormat: "value", numberFormat: "currency", currency: "EUR" },
      { ...labels, dataLabelFormat: "value" },
    ],
  ],
  titles: [[{ xAxisLabel: "ZZ" }], [{ yAxisLabel: "ZZ" }]],
  nulls: [[{ nullHandling: "zero" }]],
  palette: [[{ palette: "colorblind" }]],
  limits: [[{ yMin: 100 }], [{ yMax: 9000 }]],
  hideX: [[{ hideXLabels: true }]],
  hideY: [[{ hideYLabels: true }]],
  grid: [[{ showGridlines: false }]],
  legend: [[{ showLegend: false }]],
  legendPlace: [[{ legendPosition: "bottom" }]],
  labelSeries: [[{ ...labels, labelSeries: ["b"] }, labels]],
  dates: [[{ dateFormat: "YYYY-MM-DD" }]],
  map: [[{ mapLevel: "town" }], [{ mapBy: "region" }], [{ mapView: "world" }], [{ mapCountry: "NO" }], [{ mapNames: false }]],
  through: [[{ seeThrough: 80 }]],
  // Lying bars have their numbers from the start.
  labels: [[labels, { showDataLabels: false }]],
  labelPlace: [[{ ...labels, dataLabelPosition: "center" }, labels]],
  labelFormat: [
    [
      { ...labels, dataLabelFormat: "percent" },
      { ...labels, dataLabelFormat: "both" },
    ],
  ],
  lines: [[{ referenceLines: [{ value: 1400, label: "ZZ", color: "#ff0000" }] }]],
  bands: [[{ referenceBands: [{ from: 1300, to: 1500, label: "ZZ", color: "#ff0000" }] }]],
  low: [[{ min: 500 }]],
  high: [[{ max: 5000 }]],
  target: [[{ target: 5000 }]],
  columns: [[{ comboBarColumns: ["b"] }]],
  right: [[{ rightColumns: ["b"] }]],
  axisFormat: [[{ axisFormat: "#,##0.00" }]],
  log: [[{ logScale: true }]],
  totals: [[{ stackTotals: true }]],
  angle: [[{ labelAngle: "upright" }]],
};

const draw = (type: string, [columns, rows]: [string[], Row[]], config: SavedConfig) => {
  const { container } = render(<WidgetChart type={type} data={{ columns, rows }} name="n" print={600} height={300} config={config} />);
  container.querySelectorAll("table").forEach((t) => t.remove());
  const html = container.innerHTML.replace(/_r_\w+_|:r\w+:/g, "");
  cleanup();
  return html;
};

/** The words someone typed, which have to be on the chart. */
const offers = (config: object) => (JSON.stringify(config).includes("ZZ") ? ["ZZ"] : []);

describe("what the editor offers for a chart type", () => {
  test.each(CHART_TYPES.map((t) => t.id))("%s: every setting that is offered does something, and the rest nothing", (type) => {
    const plain = ANSWERS.map((a) => draw(type, a, {}));
    const wrong = Object.entries(TRIED).flatMap(([setting, tries]) => {
      const seen = tries.map(([config, beside]) =>
        ANSWERS.some((a, i) => {
          const html = draw(type, a, config);
          return html !== (beside ? draw(type, a, beside) : plain[i]) && (offers(config).every((said) => html.includes(said)));
        }),
      );
      const [works, some] = [seen.every(Boolean), seen.some(Boolean)];
      // A goal can also be saved as the highest value. A row without a name says nothing of its number.
      if ((type === "progress" && setting === "high") || (["pie", "donut", "treemap", "funnel"].includes(type) && setting === "nulls")) return [];
      const offered = setting === "textSize" || setting === "currency" || uses(type, setting as Setting);
      if (setting === "currency") return some ? [] : ["currency does nothing"];
      return offered && !works ? [`${setting} does nothing`] : !offered && some ? [`${setting} is not offered`] : [];
    });
    expect(wrong).toEqual([]);
  });

  test.each(CHART_TYPES.map((t) => t.id))("%s: every name with a colour field gets that colour", (type) => {
    ANSWERS.forEach(([columns, rows], i) => {
      const answer: [string[], Row[]] = [columns, rows.map((r) => r.map((v) => v ?? 1111))];
      const plain = draw(type, answer, {});
      if (plain.includes("hv-empty") || !plain.includes("<")) return;
      const dull = coloured(type, ...answer).filter((name) => draw(type, answer, { seriesColors: { [name]: "#123456" } }) === plain);
      expect({ i, dull }).toEqual({ i, dull: [] });
    });
  });
});

describe("how a column is read", () => {
  const YEARS = { columns: ["year", "sales"], rows: [[2024, 10], [2025, 12]] as Row[] };

  test("takes a year for a name when somebody says so", () => {
    expect(analyzeColumns(YEARS.columns, YEARS.rows)[0].isNumeric).toBe(true);
    const [year, sales] = analyzeColumns(YEARS.columns, YEARS.rows, { year: "category" });
    expect([year.isNumeric, sales.isNumeric]).toEqual([false, true]);
  });

  test("puts the columns somebody has chosen on the axes, without a colour", () => {
    const columns = ["region", "city", "sales", "cost"];
    const rows: Row[] = [["North", "Oslo", 10, 4], ["South", "Bergen", 12, 5]];
    const { container } = render(<SavedChart type="bar" columns={columns} rows={rows} config={{ columnEncoding: { x: "city", y: "cost" } } as SavedConfig} name="Cost" />);
    const text = container.textContent ?? "";
    expect(text).toContain("Bergen");
    expect(text).not.toContain("North");
    expect(container.querySelectorAll(".hv-mark")).toHaveLength(2);
  });

  test("asks only for what the chart uses", () => {
    expect(rolesOf("bubble")).toContain("size");
    expect(rolesOf("bar")).not.toContain("size");
  });
});

test("numbers on lines that lie close do not stand on each other, and are short", () => {
  const at = months.map((m, i): Row => [m, 39.057 + (i % 2), 38.4 + (i % 3) / 2]);
  const { container } = render(<WidgetChart type="line" data={{ columns: ["month", "a", "b"], rows: at }} name="n" print={600} height={300} config={labels} />);
  const said = [...container.querySelectorAll<SVGTextElement>("svg text.hv-halo")].map((t) => ({ x: Number(t.getAttribute("x")), y: Number(t.getAttribute("y")), text: t.textContent! }));
  expect(said.length).toBeGreaterThan(months.length);
  expect(said.map((t) => t.text)).toContain("39.1");
  said.forEach((a, i) => said.slice(i + 1).forEach((b) => expect(Math.abs(a.y - b.y) >= 9 || Math.abs(a.x - b.x) >= 15, `${JSON.stringify([a, b])}`).toBe(true)));
});
