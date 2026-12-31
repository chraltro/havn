import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import saved from "../../../tests/fixtures/saved_dashboards.json";
import Chart from "./Chart";
import Kpi, { type KpiConfig } from "./Kpi";
import SavedChart from "./SavedChart";
import { svgMarkup } from "./export";
import { unitsNote } from "./style";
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
  it("covers every type there was", () => {
    const later = ["map"];
    expect(new Set(widgets.map((w) => w.chart_type))).toEqual(new Set(CHART_TYPES.map((t) => t.id).filter((id) => !later.includes(id))));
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

  it.each(["combo", "line"])("reads a line of a %s on the right only when someone has asked for it", (type) => {
    const rows: Row[] = [["2026-01-01", 900000, 31], ["2026-02-01", 1200000, 35]];
    const columns = ["month", "Revenue", "Margin %"];
    const right = (config?: ChartConfig) => {
      const { container, unmount } = render(<SavedChart type={type} columns={columns} rows={rows} config={config} />);
      const x = Math.max(...[...container.querySelectorAll("svg text")].filter((t) => t.textContent === "Margin %").map((t) => Number(t.getAttribute("x"))));
      const panels = container.querySelectorAll(".hv-axis").length;
      unmount();
      return { there: x > 300, panels };
    };
    expect(right().there).toBe(false);
    expect(right({ rightColumns: ["Margin %"] })).toEqual({ there: true, panels: 1 });
    // One that is not there, or all of them, is no second scale.
    expect(right({ rightColumns: ["gone"] }).there).toBe(false);
    expect(right({ rightColumns: ["Revenue", "Margin %"] }).there).toBe(type === "combo");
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

describe("what somebody has set in the engineer view", () => {
  const SALES: Row[] = [["2026-01-01", "North", 10], ["2026-01-01", "South", 20], ["2026-02-01", "North", 12], ["2026-02-01", "South", 25]];
  const keys = (c: HTMLElement) => Object.fromEntries([...c.querySelectorAll<HTMLElement>(".hv-keys li")].map((li) => [li.textContent, li.querySelector<HTMLElement>(".hv-key")!.style.background]));
  const marks = (c: HTMLElement) => [...c.querySelectorAll<HTMLElement>(".hv-mark")].map((m) => m.style.getPropertyValue("--hv-c"));

  it("keeps the colour of a name when the page opens with the others filtered away", () => {
    const config = { colorNames: ["North", "South", "East"] };
    const all = render(<SavedChart type="stacked" columns={["month", "who", "n"]} rows={SALES} config={config} />);
    const before = keys(all.container);
    cleanup();
    const { container } = render(<SavedChart type="stacked" columns={["month", "who", "n"]} rows={SALES.filter((r) => r[1] === "South")} config={config} />);
    expect(new Set(marks(container))).toEqual(new Set([before.South]));
    cleanup();
    const other = render(<SavedChart type="stacked" columns={["month", "who", "n"]} rows={[...SALES, ["2026-02-01", "West", 3]]} config={config} />);
    expect(keys(other.container)).toMatchObject({ North: before.North, South: before.South });
    expect(new Set(Object.values(keys(other.container))).size).toBe(3);
  });

  it("gives all the columns one colour, and one of them its own", () => {
    const { container } = render(<SavedChart type="bar" columns={["who", "n"]} rows={[["a", 1], ["b", 2], ["c", 3]]} config={{ seriesColors: { n: "#111111", b: "#222222" } }} />);
    expect(marks(container)).toEqual(["#111111", "#222222", "#111111"]);
  });

  it("puts the numbers over the columns of a combo, and only on the series somebody has picked", () => {
    const rows: Row[] = [["2026-01-01", 41, 52], ["2026-02-01", 43, 54]];
    const numbers = (config: ChartConfig) => {
      const { container, unmount } = render(<SavedChart type="combo" columns={["month", "a", "b"]} rows={rows} config={{ showDataLabels: true, ...config }} />);
      const found = [...container.querySelectorAll("svg text")].filter((t) => /^(41|43|52|54)$/.test(t.textContent ?? "")).map((t) => [t.textContent, Number(t.getAttribute("y"))] as const);
      unmount();
      return Object.fromEntries(found);
    };
    const [foot, over] = [numbers({}), numbers({ dataLabelPosition: "above" })];
    expect(over["41"]).toBeLessThan(foot["41"]);
    expect(Object.keys(numbers({ labelSeries: ["b"] }))).toEqual(["52", "54"]);
  });

  it("takes the numbers off lying bars and gives them an axis", () => {
    const { container } = render(<SavedChart type="hbar" columns={["who", "n"]} rows={[["a", 37], ["b", 91]]} config={{ showDataLabels: false }} />);
    const texts = [...container.querySelectorAll("svg text")].map((t) => t.textContent);
    expect(texts).toContain("100");
    expect(texts).not.toContain("37");
  });

  it("says a column in the box at a mark without drawing it", () => {
    const config: ChartConfig = { tipColumns: ["orders", "manager"] };
    const { container } = render(<SavedChart type="bar" columns={["who", "sales", "orders", "manager"]} rows={[["a", 37, 1204, "Kari"], ["b", 91, 7, null]]} config={config} />);
    expect(container.querySelectorAll(".hv-mark")).toHaveLength(2);
    fireEvent.keyDown(screen.getByRole("img"), { key: "Home" });
    expect(tip(container)).toBe("a37orders1,204managerKari");
  });

  it("leaves the shares and the total out of the box when somebody has asked", () => {
    const { container } = render(<Chart type="stacked" columns={["region", "a", "b"]} rows={[["North", 10, 5]]} config={{ tipShare: false, tipTotal: false }} />);
    fireEvent.keyDown(screen.getByRole("img"), { key: "Home" });
    expect(tip(container)).toBe("Northa10b5");
  });

  it("has the key beside the chart", () => {
    const { container } = render(<Chart type="line" columns={COLUMNS} rows={MONTHS} config={{ legendPosition: "right" }} />);
    expect(container.querySelector(".hv-in")).toHaveAttribute("data-keys", "right");
  });

  it("says in the title what the numbers are written in, once", () => {
    expect(unitsNote({ displayUnits: "thousands" }, "Sales", "en")).toBe("in thousands");
    expect(unitsNote({ displayUnits: "thousands" }, "Salg", "nb")).toBe("i tusen");
    for (const title of ["Sales, NOK thousand", "Salg, TNOK", "Salg i 1000 kroner"]) expect(unitsNote({ displayUnits: "thousands" }, title)).toBeNull();
    expect(unitsNote({ displayUnits: "thousands", numberFormat: "percent" }, "Sales")).toBeNull();
  });
});

describe("a key figure", () => {
  const card = (rows: Row[], config: KpiConfig) => render(<Kpi columns={["Costs", "Last year"]} rows={rows} config={config} />).container;

  it("takes its size, place and colour, and has its sign on both numbers", () => {
    const box = card([[1200, 1000]], { textSize: "large", kpiAlign: "left", kpiColor: "#12355b", suffix: "%", kpiConditionalRules: [{ op: ">", value: 5000, color: "#ff0000" }] });
    expect(box.querySelector(".hv-kpi")).toHaveClass("hv-kpi-left");
    expect(box.querySelector<HTMLElement>(".hv-kpi")!.style.getPropertyValue("--hv-scale")).not.toBe("");
    expect(box.querySelector<HTMLElement>(".hv-kpi-value")!.style.color).toMatch(/^light-dark\((#12355b|rgb\(18, 53, 91\)), /);
    expect(plain(box.textContent)).toContain("Last year: 1K%");
  });

  it("shows a rise in costs as bad when lower is better", () => {
    expect(card([[1200, 1000]], {}).querySelector(".hv-kpi-change")).toHaveClass("hv-up");
    cleanup();
    expect(card([[1200, 1000]], { lowIsGood: true }).querySelector(".hv-kpi-change")).toHaveClass("hv-down");
    cleanup();
    expect(card([[800, 1000]], { lowIsGood: true }).querySelector(".hv-kpi-change")).toHaveClass("hv-up");
  });

  it("still says what it is held against when a filter leaves nothing there", () => {
    expect(plain(card([[1200, null]], {}).textContent)).toContain("Last year");
  });
});
