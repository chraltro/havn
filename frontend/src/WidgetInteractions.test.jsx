import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { api } from "./api";
import WidgetInteractions, { clickOf } from "./WidgetInteractions";

vi.mock("./api", () => ({ api: { drillChoices: vi.fn() } }));

const DASHBOARD = {
  filters: [{ id: "f", label: "Customer", column: "customer_name" }],
  widgets: [
    { id: "a", title: "Revenue", widget_type: "chart" },
    { id: "b", title: "Costs", widget_type: "chart", config: { click: "none" } },
    { id: "c", title: "Total", widget_type: "kpi" },
    { id: "me", title: "Mine", widget_type: "chart" },
  ],
};

function show(config = {}, sql = "") {
  const setConfig = vi.fn();
  render(<WidgetInteractions widget={{ id: "me" }} dashboard={DASHBOARD} widgetType="chart" config={config} setConfig={setConfig} sql={sql}
    tr={(text, blanks) => text.replace(/\{(\w+)\}/g, (_, k) => blanks[k])} st={{}} />);
  return setConfig;
}

describe("what reacts to what", () => {
  it("lists the filters and the charts that can be clicked, all followed from the start", () => {
    const setConfig = show();
    expect(screen.getAllByRole("checkbox").every((c) => c.checked)).toBe(true);
    expect(screen.queryByLabelText("Clicks in Costs")).toBeNull();
    expect(screen.queryByLabelText("Clicks in Mine")).toBeNull();
    fireEvent.click(screen.getByLabelText("Clicks in Revenue"));
    expect(setConfig).toHaveBeenLastCalledWith({ ignores: { clicks: ["a"] } });
    fireEvent.click(screen.getByLabelText("The filter Customer"));
    expect(setConfig).toHaveBeenLastCalledWith({ ignores: { filters: ["customer_name"] } });
  });

  it("leaves nothing behind when everything is followed again", () => {
    const setConfig = show({ ignores: { filters: ["customer_name"], clicks: [] } });
    fireEvent.click(screen.getByLabelText("The filter Customer"));
    expect(setConfig).toHaveBeenLastCalledWith({ ignores: undefined });
  });

  it("chooses what a click does", () => {
    const setConfig = show({ drill_down: { enabled: true } });
    const choice = screen.getByLabelText("When somebody clicks this chart");
    expect(choice.value).toBe("drill");
    fireEvent.change(choice, { target: { value: "none" } });
    expect(clickOf({ widget_type: "chart", config: setConfig.mock.calls[0][0] })).toBe("none");
    fireEvent.change(choice, { target: { value: "filter" } });
    expect(clickOf({ widget_type: "chart", config: setConfig.mock.calls[1][0] })).toBe("filter");
  });
});

describe("what a click opens", () => {
  it("is chosen one click at a time, with a date by day or month", async () => {
    api.drillChoices.mockResolvedValue({ columns: [{ column: "product_group", timed: false }, { column: "order_date", timed: true }] });
    const setConfig = show({ drill_down: { enabled: true, by: [{ column: "product_group" }] } }, "SELECT 1");
    expect(await screen.findByLabelText("Divided by")).toHaveValue("product_group|");
    const next = screen.getByLabelText("And on click 2");
    await screen.findAllByText("Order date, by day");
    fireEvent.change(next, { target: { value: "order_date|day" } });
    expect(setConfig).toHaveBeenLastCalledWith({ drill_down: { enabled: true, by: [{ column: "product_group" }, { column: "order_date", grain: "day" }] } });
    fireEvent.change(next, { target: { value: "rows" } });
    expect(setConfig.mock.lastCall[0].drill_down.by.at(-1)).toEqual({ rows: true });
  });

  it("says where it cannot be chosen", () => {
    show({ drill_down: { enabled: true } });
    expect(screen.getByText(/with a table or SQL of its own/)).toBeTruthy();
  });
});
