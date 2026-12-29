import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

const METRICS = [
  { name: "revenue", label: "Sales", description: "Without VAT", model: "gold.sales", unit: "kr", dimensions: ["city", "product"], time_dimension: "month", source_path: "metrics/sales.yml" },
  { name: "open_items", label: "", description: "", model: "gold.debt", unit: "", dimensions: ["customer"], time_dimension: null, source_path: "metrics/debt.yml" },
];
const api = {
  getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
  listTables: vi.fn(() => Promise.resolve([{ schema: "gold", name: "sales", type: "table" }])),
  describeTable: vi.fn(() => Promise.resolve({ columns: [] })),
  sampleTable: vi.fn(() => Promise.resolve(null)),
  metrics: vi.fn(() => Promise.resolve({ metrics: METRICS, errors: [] })),
  previewWidget: vi.fn(() => Promise.resolve({ columns: ["month", "revenue"], rows: [["2026-01-01", 5]], row_count: 1, tile: { form: "line", title: "Sales per month", labels: {} } })),
};
vi.mock("./api", () => ({ api }));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: WidgetEditor } = await import("./WidgetEditor");

let ctx;
const open = async (widget) => {
  render(<DashboardContext.Provider value={ctx}><WidgetEditor widget={widget} onClose={vi.fn()} onSave={vi.fn()} /></DashboardContext.Provider>);
  await act(async () => {});
};
const figures = () => fireEvent.click(screen.getByRole("button", { name: "A metric" }));
const button = (name) => screen.getByRole("button", { name });

beforeEach(() => {
  api.previewWidget.mockClear();
  ctx = {
    dashboard: { id: "d1", settings: {} }, widgetData: {}, refreshWidget: vi.fn(), crossFilters: [], globalFilters: {}, parameters: {}, period: "2026",
    addWidget: vi.fn(() => Promise.resolve({ id: "new" })), updateWidget: vi.fn(() => Promise.resolve({ id: "w1" })),
  };
});

describe("the figures of metrics/ in the widget editor", () => {
  it("can be picked, split and added, and the widget keeps the name of the figure", async () => {
    await open(null);
    figures();
    fireEvent.click(button(/Sales/));
    expect(button("Month")).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(api.previewWidget).toHaveBeenCalled());
    expect(api.previewWidget.mock.calls[0][1]).toMatchObject({ source: "metric", source_ref: "revenue", chart_type: "line", config: { spec: { dimensions: [], grain: "month" } }, period: "2026" });
    fireEvent.click(button("Quarter"));
    fireEvent.click(button("City"));
    fireEvent.click(button("Add to dashboard"));
    await waitFor(() => expect(ctx.addWidget).toHaveBeenCalled());
    expect(ctx.addWidget.mock.calls[0][0]).toMatchObject({ source: "metric", source_ref: "revenue", sql_query: null, title: "", chart_type: "line", config: { split: true, spec: { dimensions: ["city"], grain: "quarter" } } });
  });

  it("start with the split they have when they have no dates, and are found by what they are called", async () => {
    await open(null);
    figures();
    fireEvent.change(screen.getByPlaceholderText("Search metrics..."), { target: { value: "open" } });
    expect(screen.queryByRole("button", { name: /Sales/ })).toBeNull();
    fireEvent.click(button(/Open items/));
    expect(button("Customer")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: "Month" })).toBeNull();
  });

  it("can take the place of a query, and give it back to a table", async () => {
    const own = { id: "w1", widget_type: "chart", chart_type: "bar", title: "Mine", sql_query: "SELECT 1 AS a", source: "sql", config: {}, position: { x: 1, y: 1, w: 8, h: 4 } };
    await open(own);
    fireEvent.click(button("Visual"));
    figures();
    fireEvent.click(button(/Sales/));
    fireEvent.click(button("Save changes"));
    await waitFor(() => expect(ctx.updateWidget).toHaveBeenCalled());
    expect(ctx.updateWidget.mock.calls[0][1]).toMatchObject({ source: "metric", source_ref: "revenue", sql_query: null, title: "Mine" });
  });

  it("show the split of a widget that has one, and change only that", async () => {
    const was = { id: "w1", widget_type: "chart", chart_type: "line", title: "", sql_query: null, source: "metric", source_ref: "revenue", config: { spec: { dimensions: [], grain: "year" } }, position: { x: 1, y: 1, w: 8, h: 4 } };
    ctx.widgetData = { w1: { columns: ["year", "revenue"], rows: [["2026-01-01", 5]], tile: { form: "line", title: "Sales", labels: {} } } };
    await open(was);
    expect(button("Year")).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button("Month"));
    fireEvent.click(button("Save changes"));
    await waitFor(() => expect(ctx.updateWidget).toHaveBeenCalled());
    const sent = ctx.updateWidget.mock.calls[0][1];
    expect(sent.config.spec).toEqual({ dimensions: [], grain: "month" });
    expect(sent).not.toHaveProperty("source");
  });
});
