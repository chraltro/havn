import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
    listTables: vi.fn(() => Promise.resolve([])),
    describeTable: vi.fn(() => Promise.resolve({ columns: [] })),
    sampleTable: vi.fn(() => Promise.resolve(null)),
    runQuery: vi.fn(() => Promise.resolve({ columns: [], rows: [] })),
  },
}));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardWidget } = await import("./DashboardWidget");
const { default: WidgetEditor } = await import("./WidgetEditor");
const { describedBy, hasQuery, widgetName } = await import("./widgetSource");

const ANSWER = {
  id: "w1", widget_type: "kpi", chart_type: null, title: "", sql_query: null, source: "answer", source_ref: "gross_margin",
  config: {}, position: { x: 1, y: 1, w: 8, h: 4 },
};
const RESULT = {
  columns: ["gross_margin_pct", "previous_period"], rows: [[40.4, 35]], row_count: 1,
  tile: { form: "figure", title: "Gross margin", unit: "%", labels: { gross_margin_pct: "Margin" } },
};

let ctx;
const show = (node) => render(<DashboardContext.Provider value={ctx}>{node}</DashboardContext.Provider>);

beforeEach(() => {
  ctx = {
    dashboard: { id: "d1", settings: {} }, editMode: false, widgetData: {},
    refreshWidget: vi.fn(), setCrossFilter: vi.fn(), crossFilters: [], showToast: vi.fn(), addWidget: vi.fn(),
    updateWidget: vi.fn(() => Promise.resolve({ id: "w1" })),
  };
});

describe("a widget that shows a saved answer", () => {
  it("has something to run, unlike a note or an empty widget", () => {
    expect(hasQuery(ANSWER)).toBe(true);
    expect(hasQuery({ widget_type: "chart", sql_query: "SELECT 1", source: "sql" })).toBe(true);
    expect(hasQuery({ widget_type: "chart", sql_query: "", source: "sql" })).toBe(false);
    expect(hasQuery({ widget_type: "text", sql_query: "# Note" })).toBe(false);
  });

  it("is loaded, and never called not configured", () => {
    show(<DashboardWidget widget={ANSWER} />);
    expect(ctx.refreshWidget).toHaveBeenCalledWith("w1");
    expect(screen.queryByText("Not configured")).toBeNull();
  });

  it("shows the answer's own title, unit and figure", () => {
    ctx.widgetData = { w1: RESULT };
    show(<DashboardWidget widget={ANSWER} />);
    expect(screen.getByText("Gross margin")).toBeInTheDocument();
    expect(screen.getByText(/40.4 %/)).toBeInTheDocument();
  });

  it("follows the form the server gives, and keeps a chart type of the same kind", () => {
    const line = { form: "line", labels: {} };
    expect(describedBy(ANSWER, line).chart_type).toBe("line");
    expect(describedBy({ ...ANSWER, widget_type: "chart", chart_type: "area" }, line).chart_type).toBe("area");
  });

  it("keeps showing the answer when only its title is edited", async () => {
    show(<WidgetEditor widget={ANSWER} onClose={vi.fn()} onSave={vi.fn()} />);
    await act(async () => {});
    expect(screen.getByRole("note")).toHaveTextContent("saved answer gross_margin");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(ctx.updateWidget).toHaveBeenCalled());
    const sent = ctx.updateWidget.mock.calls[0][1];
    expect(sent).not.toHaveProperty("source");
    expect(sent).not.toHaveProperty("sql_query");
    expect(sent.title).toBe("");
  });

  it("becomes an SQL widget when it is given SQL", async () => {
    show(<WidgetEditor widget={{ ...ANSWER, sql_query: "SELECT 1" }} onClose={vi.fn()} onSave={vi.fn()} />);
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(ctx.updateWidget).toHaveBeenCalled());
    expect(ctx.updateWidget.mock.calls[0][1]).toMatchObject({ source: "sql", sql_query: "SELECT 1" });
  });
});

describe("what a widget is called", () => {
  it("is its title, what it shows, or its kind in words", () => {
    expect(widgetName({ title: "Sales", widget_type: "chart" }, "Other")).toBe("Sales");
    expect(widgetName({ title: "", widget_type: "chart" }, "Revenue")).toBe("Revenue");
    expect(widgetName({ widget_type: "chart", chart_type: "donut" })).toBe("Donut chart");
    expect(widgetName({ widget_type: "chart", chart_type: "gone" })).toBe("Chart");
    expect(widgetName({ widget_type: "text" })).toBe("Note");
    expect(widgetName({ widget_type: "divider" })).toBe("Line");
  });
});

describe("what was pressed", () => {
  it("is said as a date where it is one", async () => {
    const { pickedText } = await import("./widgetSource");
    expect(pickedText("month_month", "2026-03-01 00:00:00")).toBe("March 2026");
    expect(pickedText("order_date", "2026-03-01")).toBe("1 Mar 2026");
    expect(pickedText("month", "Mar")).toBe("Mar");
    expect(pickedText("year", 2026)).toBe("2026");
  });
});
