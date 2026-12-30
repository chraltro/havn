import { afterEach, describe, expect, it } from "vitest";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import WidgetContent from "./WidgetContent";

afterEach(cleanup);

const legend = () => [...document.querySelectorAll(".hv-keys li")].map((k) => k.textContent);
const series = (name, over) => ({ name, unit: null, panel: 0, mark: "stack", rest: false, ...over });
const widget = (chart_type, config = {}) => ({ id: "w", widget_type: "chart", chart_type, title: "", source: "answer", source_ref: "a", config });

describe("a widget that shows a saved answer", () => {
  it("draws every series the answer has", () => {
    const names = ["A", "B", "C", "D", "E", "Other"];
    const data = { columns: ["month", ...names], rows: [["2026-10-01", 1, 2, 3, 4, 5, 6], ["2026-11-01", 1, 2, 3, 4, 5, 6]], tile: { grain: "month", labels: {}, series: names.map((n) => series(n)) } };
    render(<WidgetContent widget={widget("stacked")} data={data} />);
    expect(legend()).toEqual(names);
  });

  it("says how many rows there are where a table has the largest of them", () => {
    const data = { columns: ["kind", "spend"], column_types: ["VARCHAR", "DOUBLE"], rows: [["Wages", 3], ["Rent", 1]], row_count: 2, tile: { counts: { names: 14 } } };
    const widget = { id: "w", widget_type: "table", config: {} };
    const { rerender } = render(<WidgetContent widget={widget} data={data} />);
    expect(screen.getByText("Showing 2 of 14 rows")).toBeTruthy();
    rerender(<WidgetContent widget={widget} data={{ ...data, tile: { counts: { names: 2 } } }} />);
    expect(screen.queryByText(/^Showing/)).toBeNull();
  });

  it("gives a percentage an axis of its own, and calls the numbers what the answer does", () => {
    const data = {
      columns: ["month", "revenue", "margin"],
      rows: [["2026-10-01", 1000000, 40], ["2026-11-01", 1100000, 41]],
      tile: { grain: "month", labels: { revenue: "Omsetning", margin: "Margin" }, series: [series("revenue", { mark: "column" }), series("margin", { unit: "%", panel: 1, mark: "line" })] },
    };
    render(<WidgetContent widget={widget("combo", { seriesColors: { margin: "#ff0000" } })} data={data} />);
    expect([...document.querySelectorAll(".hv-title")].map((t) => t.textContent)).toEqual(["Omsetning", "Margin (%)"]);
    expect(document.querySelector(".hv-line").outerHTML + document.querySelector(".hv-line").parentElement.outerHTML).toContain("#ff0000");
  });
});
