import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act } from "@testing-library/react";
import { openedWidget, stepText } from "./widgetDrill";

const queryWidget = vi.fn();
vi.mock("./api", () => ({ api: { queryWidget: (...a) => queryWidget(...a) } }));
// A chart is measured before it is drawn. Here a mark is a button.
vi.mock("./WidgetContent", () => ({
  standsBare: () => false,
  isStill: () => false,
  default: ({ widget, data, onPick }) => (
    <div data-testid={`${widget.widget_type} ${widget.chart_type}`}>
      {data.rows.map(([name]) => <button key={name} type="button" onClick={() => onPick(data.columns[0], name)}>{name}</button>)}
    </div>
  ),
}));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardWidget } = await import("./DashboardWidget");

const MARCH = { column: "sold_month", value: "2026-03-01 00:00:00" };
const months = { columns: ["sold_month", "amount"], rows: [[MARCH.value, 9]], row_count: 1, _fetchedAt: "1" };
const products = { columns: ["product", "amount"], rows: [["Saw", 9]], row_count: 1, drill: { from: "sold_month", to: "product", left: 1 } };
const rows = { columns: ["sold", "product"], rows: [["2026-03-04", "Saw"]], row_count: 1, drill: { from: "sold_month", rows: true, left: 0 } };
let ctx;

function page(by) {
  const widget = { id: "w1", widget_type: "chart", chart_type: "line", title: "Sales", sql_query: "SELECT 1", position: { h: 4 }, config: { drill_down: { enabled: true, by } } };
  return <DashboardContext.Provider value={ctx}><DashboardWidget widget={widget} /></DashboardContext.Provider>;
}
const press = (name) => act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
const asked = () => queryWidget.mock.lastCall;

beforeEach(() => {
  queryWidget.mockReset().mockImplementation(async (d, w, f, p, period, draft, { drill } = {}) => (drill?.length === 2 ? rows : products));
  ctx = { dashboard: { id: "d1" }, globalFilters: { region: "north" }, parameters: { rate: 2 }, period: "2026", crossFilters: [],
    widgetData: { w1: months }, refreshWidget: vi.fn(), setCrossFilter: vi.fn() };
});

describe("a chart that opens into what a mark is made of", () => {
  it("asks for the next step with what the viewer has picked, and goes back along the path", async () => {
    render(page([{ column: "product" }, { rows: true }]));
    await press(MARCH.value);
    expect(asked().slice(0, 5)).toEqual(["d1", "w1", { region: "north" }, { rate: 2 }, "2026"]);
    expect(asked()[6].drill).toEqual([MARCH]);
    expect(screen.getByText("March 2026")).toBeTruthy();
    // Names are not points on a line.
    expect(screen.getByTestId("chart bar")).toBeTruthy();
    await press("Saw");
    expect(asked()[6].drill).toEqual([MARCH, { column: "product", value: "Saw" }]);
    expect(screen.getByTestId("table line")).toBeTruthy();
    await press("2026-03-04");
    expect(queryWidget).toHaveBeenCalledTimes(2);
    await press("March 2026");
    expect(asked()[6].drill).toEqual([MARCH]);
    await press("All");
    expect(screen.getByRole("button", { name: MARCH.value })).toBeTruthy();
  });

  it("is asked for again when the chart has new numbers", async () => {
    const view = render(page([{ column: "product" }]));
    await press(MARCH.value);
    ctx = { ...ctx, globalFilters: { region: "south" }, widgetData: { w1: { ...months, _fetchedAt: "2" } } };
    await act(async () => { view.rerender(page([{ column: "product" }])); });
    expect(asked()[2]).toEqual({ region: "south" });
    expect(asked()[6].drill).toEqual([MARCH]);
  });

  it("shows only what was pressed when nothing is chosen, as before", async () => {
    render(page(undefined));
    await press(MARCH.value);
    expect(asked()[2]).toEqual({ region: "north", sold_month: MARCH.value });
    expect(asked()[6].drill).toBeUndefined();
  });
});

describe("openedWidget", () => {
  it("keeps a line for dates, and lies down when there are many names", () => {
    const line = { chart_type: "line", config: { encoding: { x: "a", y: "n" } } };
    expect(openedWidget(line, { from: "a", to: "b", timed: true }, 40)).toMatchObject({ chart_type: "line", config: { encoding: { x: "b", y: "n" } } });
    expect(openedWidget(line, { from: "a", to: "b" }, 40).chart_type).toBe("hbar");
    expect(openedWidget({ chart_type: "combo" }, { from: "a", to: "b" }, 3).chart_type).toBe("grouped");
    expect(openedWidget(line, null, 0)).toBe(line);
  });

  it("names a mark without a name", () => expect(stepText({ column: "a", value: null })).toBe("(empty)"));
});
