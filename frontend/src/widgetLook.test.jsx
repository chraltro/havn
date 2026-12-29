import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, act } from "@testing-library/react";
import DashboardContext from "./DashboardContext";
import CopyLook from "./CopyLook";
import { withLook } from "./widgetLook";

const SALES = {
  id: "a", widget_type: "chart", chart_type: "combo", title: "Sales", sql_query: "SELECT 1",
  config: { bgColor: "#f3ede2", seriesColors: { Actual: "#12355b", Budget: "#e4572e" }, showGridlines: false, yMax: 2000, decimalPrecision: 0, page_id: "main", drill_down: { enabled: true } },
};
const DATA = { columns: ["Month", "Actual", "Budget"], rows: [["2026-01-01", 5, 6]] };
const COSTS = { id: "b", widget_type: "chart", chart_type: "bar", title: "Costs", config: { page_id: "two", yMin: 5, seriesColors: { Costs: "#000000" }, textSize: "large", decimalPrecision: 2 } };

describe("withLook", () => {
  it("gives the colours, the background and the grid, and leaves what the other one shows", () => {
    expect(withLook(COSTS, SALES, { data: DATA })).toEqual({
      page_id: "two", yMin: 5, decimalPrecision: 2, bgColor: "#f3ede2", showGridlines: false,
      seriesColors: { Actual: "#12355b", Budget: "#e4572e" }, palette: ["#12355b", "#e4572e"],
    });
    expect(withLook(COSTS, SALES, { data: DATA, numbers: true }).decimalPrecision).toBe(0);
  });

  it("gives a key figure the background only, and a chart without a grid keeps out of it", () => {
    expect(withLook({ widget_type: "kpi", config: { kpiDecimals: 1 } }, SALES, { numbers: true })).toEqual({ kpiDecimals: 1, bgColor: "#f3ede2" });
    expect(withLook({ widget_type: "chart", chart_type: "pie", config: {} }, SALES, { data: DATA })).not.toHaveProperty("showGridlines");
  });
});

describe("CopyLook", () => {
  it("copies to the ones that are ticked, in one step", async () => {
    const updateWidgets = vi.fn().mockResolvedValue(true);
    const onClose = vi.fn();
    const ctx = { dashboard: { id: "d", widgets: [SALES, COSTS, { id: "c", widget_type: "kpi", title: "Total", config: {} }, { id: "x", widget_type: "divider" }] }, widgetData: { a: DATA }, updateWidgets };
    render(<DashboardContext.Provider value={ctx}><CopyLook widget={SALES} pages={[{ id: "main", name: "Main" }, { id: "two", name: "Two" }]} onClose={onClose} /></DashboardContext.Provider>);
    expect(screen.getByRole("button", { name: "Copy" })).toBeDisabled();
    expect(screen.getAllByRole("checkbox")).toHaveLength(4);
    fireEvent.click(screen.getByLabelText(/^Costs/));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Copy to 1" })); });
    expect(updateWidgets).toHaveBeenCalledWith([{ id: "b", updates: { config: withLook(COSTS, SALES, { data: DATA }) } }]);
    expect(onClose).toHaveBeenCalled();
  });
});
