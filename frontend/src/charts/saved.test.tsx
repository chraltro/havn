import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import saved from "../../../tests/fixtures/saved_dashboards.json";
import Chart from "./Chart";
import SavedChart from "./SavedChart";
import { svgMarkup } from "./export";
import { CHART_TYPES, type ChartConfig, type Row } from "./types";

/*
 * The dashboards of tests/fixtures/saved_dashboards.json were made before
 * these charts. Every one of them has to open and be drawn.
 */
type Result = { columns: string[]; rows: Row[] };
const widgets = saved.export.widgets.filter((w) => w.widget_type === "chart");
const answers = saved.results.map((r) => r.results as unknown as Record<string, Result>);
const plain = (s: string | null | undefined) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
afterEach(cleanup);

const draw = (w: (typeof widgets)[number], result: Result, props = {}) => {
  return render(<SavedChart type={w.chart_type!} columns={result.columns} rows={result.rows} config={w.config as ChartConfig} name={w.title} {...props} />);
};
const MARKS = ".hv-mark, .hv-line, .hv-area, .hv-piece, .hv-point, .hv-slice, .hv-cell, .hv-flow, .hv-box, .hv-shape";

describe("charts saved before", () => {
  it("covers every type there is", () => {
    expect(new Set(widgets.map((w) => w.chart_type))).toEqual(new Set(CHART_TYPES.map((t) => t.id)));
  });

  it.each(widgets.map((w) => [w.title, w] as const))("draws %s with numbers that hold", (_, w) => {
    for (const all of answers) {
      const result = all[w.id];
      if (!result?.columns?.length) continue;
      const { container } = draw(w, result);
      const svg = screen.getByRole("img");
      expect(container.innerHTML).not.toMatch(/NaN|Infinity|undefined|\[object/);
      expect(svg).toHaveAccessibleName();
      expect(container.querySelectorAll(".hv-sr tbody tr").length).toBeGreaterThan(0);
      if (result.rows.length) expect(container.querySelectorAll(MARKS).length).toBeGreaterThan(0);
      cleanup();
    }
  });

  it.each(CHART_TYPES.map((t) => t.id))("%s says what is wrong instead of failing", (type) => {
    const odd: Result[] = [
      { columns: [], rows: [] },
      { columns: ["a"], rows: [] },
      { columns: ["a"], rows: [[null]] },
      { columns: ["a"], rows: [["text"]] },
      { columns: ["a", "b"], rows: [["x", null], [null, "7.5"], ["x", 0]] },
      { columns: ["a", "b", "c"], rows: [["x", "y", -4], ["y", "x", -4]] },
      { columns: ["a", "b", "c", "d"], rows: [[0, 0, 0, 0]] },
      { columns: ["day", "n"], rows: [["2026-01-01", 1e12]] },
    ];
    for (const { columns, rows } of odd) {
      const { container } = render(<Chart type={type} columns={columns} rows={rows} name="Odd" />);
      expect(container.innerHTML).not.toMatch(/NaN|Infinity|undefined/);
      expect(container.querySelector("svg, .hv-empty")).not.toBeNull();
      cleanup();
    }
  });

  it("draws a type it does not know as columns", () => {
    const { container } = render(<Chart type="hologram" columns={["a", "b"]} rows={[["x", 2], ["y", 3]]} />);
    expect(container.querySelectorAll(".hv-mark")).toHaveLength(2);
  });
});

const MONTHS: Row[] = [
  ["2026-01-01 00:00:00", 5, 3400],
  ["2026-02-01 00:00:00", null, 4000],
  ["2026-03-01 00:00:00", -2, 3500],
];
const COLUMNS = ["month", "a", "b"];
const tip = (c: HTMLElement) => plain(c.querySelector(".hv-tip")?.textContent);

describe("reading a chart", () => {
  it("reads every series at a place, and the sum of a stack", () => {
    const { container } = render(<Chart type="stacked" columns={["region", "a", "b"]} rows={[["North", 10, 5], ["South", 4, 6]]} />);
    fireEvent.keyDown(screen.getByRole("img"), { key: "Home" });
    expect(tip(container)).toBe("Northa10 (67%)b5 (33%)Total15");
  });

  it("gives the cell that was clicked, as it came", () => {
    const pick = vi.fn();
    render(<Chart type="line" columns={COLUMNS} rows={MONTHS} onPick={pick} />);
    const svg = screen.getByRole("img");
    fireEvent.keyDown(svg, { key: "End" });
    fireEvent.keyDown(svg, { key: "Enter" });
    expect(pick).toHaveBeenCalledWith("month", "2026-03-01 00:00:00");
  });

  it("gives numbers of different size a panel each and never a second axis", () => {
    const { container } = render(<Chart type="combo" columns={COLUMNS} rows={MONTHS} />);
    expect(container.querySelectorAll(".hv-axis")).toHaveLength(1);
    const texts = [...container.querySelectorAll("svg g > text")].map((t) => t.getAttribute("text-anchor"));
    expect(new Set(texts)).toEqual(new Set(["end"]));
  });

  it("keeps the colour of a series when a filter takes another away", () => {
    const rows: Row[] = [["2026-01-01", 1, 2, 3]];
    const look = (c: HTMLElement) => Object.fromEntries([...c.querySelectorAll<HTMLElement>(".hv-keys li")].map((li) => [li.textContent, li.querySelector<HTMLElement>(".hv-key")!.style.background]));
    const { container, rerender } = render(<Chart type="bar" columns={["month", "a", "b", "c"]} rows={rows} />);
    const before = look(container);
    rerender(<Chart type="bar" columns={["month", "b", "c"]} rows={rows.map(([m, , b, c]) => [m, b, c])} />);
    expect(look(container)).toEqual({ b: before.b, c: before.c });
  });

  it("leaves negative parts out of a pie and says so", () => {
    render(<Chart type="pie" columns={["k", "v"]} rows={[["x", 5], ["y", -3], ["z", 5]]} />);
    expect(screen.getByText("1 negative left out.")).toBeInTheDocument();
  });
});

describe("a chart as a picture", () => {
  it("carries its colours with it", () => {
    const { container } = render(
      <div style={{ backgroundColor: "rgb(10, 20, 30)" }}>
        <Chart type="bar" columns={["k", "v"]} rows={[["x", 5]]} config={{ seriesColors: { v: "#ff0000" } }} />
      </div>,
    );
    const svg = container.querySelector("svg")!;
    svg.querySelector<SVGElement>(".hv-mark")!.style.opacity = "0.4";
    const { text } = svgMarkup(svg, [{ name: "v", color: "rgb(255, 0, 0)" }]);
    expect(text).toContain("rgb(10, 20, 30)");
    expect(text).toMatch(/opacity:0.4.*fill="rgb\(255, 0, 0\)"/);
    expect(text).not.toMatch(/class=|var\(/);
  });
});
