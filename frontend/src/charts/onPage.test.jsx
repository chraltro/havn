import { describe, expect, it, vi } from "vitest";
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import Bars from "./Bars";
import Chart from "./Chart";
import { OnPageContext, useOnPage } from "./onPage";
import SeriesChart from "./SeriesChart";
import WidgetChart from "./WidgetChart";

const MONTHS = ["2026-01-01", "2026-02-01", "2026-03-01"];
const LONG = MONTHS.flatMap((m, i) => [[m, "Tools", 10 + i], [m, "Wear", 30 + i]]);
const Page = ({ pressed = [], picked = false, children }) => <OnPageContext.Provider value={useOnPage(pressed, picked)}>{children}</OnPageContext.Provider>;
const colorsOf = (container) => [...container.querySelectorAll(".hv-mark")].map((m) => m.style.getPropertyValue("--hv-c"));
const pressAt = (svg, x, y) => {
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: Number(svg.getAttribute("width")), height: Number(svg.getAttribute("height")) });
  fireEvent.click(svg, { clientX: x, clientY: y });
};

describe("a chart on a page", () => {
  it("gives the month and the name when a piece of a stack is pressed", () => {
    const onPick = vi.fn();
    const { container } = render(<WidgetChart type="stacked" data={{ columns: ["month", "product_group", "revenue"], rows: LONG }} print={600} height={300} onPick={onPick} />);
    const svg = container.querySelector("svg");
    const d = container.querySelectorAll(".hv-mark")[1].getAttribute("d"); // the upper piece of the first month
    const [x, y] = /M([\d.]+)[ ,]([\d.]+)/.exec(d).slice(1).map(Number);
    pressAt(svg, x + 5, y - 5);
    expect(onPick).toHaveBeenCalledTimes(1);
    expect(onPick.mock.calls[0].slice(0, 2)).toEqual(["month", "2026-01-01"]);
    expect(onPick.mock.calls[0][2]).toMatchObject({ column: "product_group" });
    // Beside the pieces it is the month alone.
    pressAt(svg, x + 5, 2);
    expect(onPick.mock.calls[1]).toEqual(["month", "2026-01-01"]);
  });

  it("keeps what is pressed marked when the pointer has left", () => {
    const { container } = render(<Page pressed={["2026-02-01"]} picked><Chart type="bar" columns={["month", "n"]} rows={MONTHS.map((m, i) => [m, i + 1])} print={600} /></Page>);
    expect([...container.querySelectorAll(".hv-mark")].map((m) => m.classList.contains("hv-quiet"))).toEqual([true, false, true]);
  });

  it("marks only the piece that was pressed", () => {
    const { container } = render(<Page pressed={["2026-01-01", "Wear"]} picked><WidgetChart type="stacked" data={{ columns: ["month", "product_group", "revenue"], rows: LONG }} print={600} height={300} /></Page>);
    expect([...container.querySelectorAll(".hv-mark")].map((m) => m.classList.contains("hv-quiet"))).toEqual([true, false, true, true, true, true]);
  });

  it("keeps the pressed name marked in a list of bars", () => {
    const { container } = render(<Page pressed={["Oslo"]} picked><Bars rows={[["Molde", 3], ["Oslo", 2]]} name="Cities" locale="en" /></Page>);
    expect([...container.querySelectorAll("li")].map((li) => li.classList.contains("hv-bar-quiet"))).toEqual([true, false]);
  });

  it("switches a series off from the legend, keeps the colours of the others, and shows one alone at two presses", () => {
    const { container } = render(<Chart type="grouped" columns={["month", "Actual", "Budget", "Forecast"]} rows={MONTHS.map((m, i) => [m, 10 + i, 12, 14])} print={600} />);
    const before = colorsOf(container);
    fireEvent.click(screen.getByRole("button", { name: "Actual" }));
    expect(screen.getByRole("button", { name: "Actual", pressed: false })).toBeInTheDocument();
    expect(colorsOf(container)).toEqual(before.slice(3));
    fireEvent.click(screen.getByRole("button", { name: "Actual" }));
    fireEvent.doubleClick(screen.getByRole("button", { name: "Budget" }));
    expect(colorsOf(container)).toEqual(before.slice(3, 6));
    fireEvent.doubleClick(screen.getByRole("button", { name: "Budget" }));
    expect(colorsOf(container)).toEqual(before);
  });

  it("keeps the order of the names when something is chosen on the page", () => {
    const parts = (names) => names.map((name) => ({ name, panel: 0, mark: "stack" }));
    const chart = (names) => <SeriesChart name="Sales" locale="en" grain="month" series={parts(names)} rows={[["2026-01-01", ...names.map(() => 1)]]} />;
    const names = (container) => [...container.querySelectorAll(".hv-key-name")].map((n) => n.textContent);
    const { container, rerender } = render(<Page>{chart(["Wear", "Power", "Safety"])}</Page>);
    rerender(<Page picked>{chart(["Wear", "Safety", "Power"])}</Page>);
    expect(names(container)).toEqual(["Wear", "Power", "Safety"]);
    rerender(<Page>{chart(["Wear", "Safety", "Power"])}</Page>);
    expect(names(container)).toEqual(["Wear", "Safety", "Power"]);
  });

  it("has the names beside a stack in the order of the pieces", () => {
    const { container } = render(<Chart type="stacked" columns={["month", "A", "B"]} rows={MONTHS.map((m) => [m, 1, 2])} config={{ legendPosition: "right" }} print={600} />);
    expect([...container.querySelectorAll(".hv-key-name")].map((n) => n.textContent)).toEqual(["B", "A"]);
  });

  it("says that there is no data, and not that a column is missing, when a column is empty", () => {
    render(<Chart type="combo" columns={["month", "Actual", "Budget"]} rows={MONTHS.map((m) => [m, null, null])} print={600} />);
    expect(screen.getByText("No data")).toBeInTheDocument();
  });
});
