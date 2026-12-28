import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("./api", () => ({ api: {} }));
vi.mock("./ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardWidget } = await import("./DashboardWidget");

let ctx;
function renderWidget(widget) {
  return render(
    <DashboardContext.Provider value={ctx}>
      <DashboardWidget widget={widget} style={{ height: "100%" }} />
    </DashboardContext.Provider>,
  );
}

beforeEach(() => {
  ctx = {
    dashboard: { id: "d1" },
    editMode: true,
    widgetData: {},
    refreshWidget: vi.fn(),
    setCrossFilter: vi.fn(),
    updateWidget: vi.fn(),
    showToast: vi.fn(),
  };
});

describe("DashboardWidget", () => {
  it("closes fullscreen on Escape without the keypress reaching the canvas", () => {
    const canvasShortcut = vi.fn();
    document.addEventListener("keydown", canvasShortcut);
    try {
      renderWidget({ id: "w1", widget_type: "text", title: "Note", config: { content: "Hello" }, position: { h: 4 } });
      fireEvent.click(screen.getByTitle(/Expand to fullscreen/));
      expect(screen.getByRole("button", { name: "Close fullscreen" })).toBeInTheDocument();

      fireEvent.keyDown(document.body, { key: "Escape" });

      expect(screen.queryByRole("button", { name: "Close fullscreen" })).toBeNull();
      expect(canvasShortcut).not.toHaveBeenCalled();
    } finally {
      document.removeEventListener("keydown", canvasShortcut);
    }
  });

  it("fetches the numbers of a saved answer, and goes by the answer's name", () => {
    const answer = { id: "a1", widget_type: "chart", chart_type: "bar", title: "", sql_query: null, source: "answer", source_ref: "revenue", config: {}, position: { h: 4 } };
    renderWidget(answer);
    expect(ctx.refreshWidget).toHaveBeenCalledWith("a1");
    expect(screen.queryByText(/No query configured/)).toBeNull();
    ctx.widgetData = { a1: { columns: ["month", "revenue"], rows: [["2026-10-01", 5]], row_count: 1, tile: { title: "Revenue per month" } } };
    renderWidget(answer);
    expect(screen.getByTitle("Revenue per month")).toBeInTheDocument();
  });

  it("lets someone who only reads take the numbers, and leaves the rest to edit mode", () => {
    ctx.editMode = false;
    ctx.widgetData = { a1: { columns: ["n"], rows: [[5]], row_count: 1 } };
    const widget = { id: "a1", widget_type: "table", title: "N", sql_query: "SELECT 5 AS n", config: {}, position: { h: 4 } };
    renderWidget(widget).unmount();
    renderWidget(widget);
    fireEvent.click(screen.getByTitle(/Widget menu/));
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
    for (const name of ["Edit", "Duplicate", "Lock", "Delete"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("says which dates a figure with no time axis is added up over", () => {
    const answer = { id: "a2", widget_type: "chart", chart_type: "hbar", title: "", sql_query: null, source: "answer", source_ref: "per-city", config: {}, position: { h: 4 } };
    const tile = { title: "Revenue per city", in_period: true, grain: null, from: "2025-12-01", to: "2026-12-01" };
    ctx.widgetData = { a2: { columns: ["city", "revenue"], rows: [["Molde", 5]], row_count: 1, tile } };
    const first = renderWidget(answer);
    expect(screen.getByText("1 Dec 2025 to 30 Nov 2026")).toBeInTheDocument();
    first.unmount();
    // A chart along time shows its dates itself, and what stands as it is now has none.
    ctx.widgetData = { a2: { ...ctx.widgetData.a2, tile: { ...tile, grain: "month" } } };
    renderWidget(answer).unmount();
    expect(screen.queryByText(/ to 30 Nov/)).toBeNull();
    ctx.widgetData = { a2: { ...ctx.widgetData.a2, tile: { ...tile, in_period: false, from: null, to: null } } };
    renderWidget(answer);
    expect(screen.queryByText(/ to 30 Nov/)).toBeNull();
  });

  it("sorts and adds up every row of a table, and lets it own the only scroller", () => {
    const rows = Array.from({ length: 120 }, (_, i) => [i, 50, 1000 + i]);
    ctx.widgetData = { t1: { columns: ["n", "margin_pct", "account_no"], rows, row_count: rows.length } };
    const { container } = renderWidget({ id: "t1", widget_type: "table", title: "Numbers", sql_query: "SELECT n", config: { showSummary: true }, position: { h: 6 } });

    const header = screen.getByTitle(/^n: click to sort/);
    fireEvent.click(header);
    fireEvent.click(header);
    expect(container.querySelector("tbody td").textContent).toBe("119");
    // Percentages and account numbers do not add up to anything.
    expect([...container.querySelectorAll("tfoot td")].map((td) => td.textContent)).toEqual(["7,140", "", ""]);

    // A sticky header pins to its nearest scroller: there must be exactly one
    // between the table and the widget, the table's own.
    const scrollers = [];
    for (let el = container.querySelector("table").parentElement; el && el !== container; el = el.parentElement) {
      if (["auto", "scroll"].includes(el.style.overflow) || ["auto", "scroll"].includes(el.style.overflowY)) scrollers.push(el);
    }
    expect(scrollers).toHaveLength(1);
  });
});
