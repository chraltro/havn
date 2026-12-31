import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MarkContext } from "./marks";
import type { Row } from "./types";
import WidgetChart, { type WidgetData } from "./WidgetChart";

afterEach(cleanup);

const offered = vi.fn(() => [{ label: "Rows", run: () => {} }]);
const series = (...names: string[]) => names.map((name) => ({ name, unit: null, panel: 0, mark: "stack" as const, rest: name === "Other" }));

/** Presses the first place of a chart with the keyboard, and gives the card that comes up. */
function press(type: string, data: WidgetData) {
  offered.mockClear();
  render(
    <MarkContext.Provider value={offered}>
      <WidgetChart type={type} data={data} name="Sales" />
    </MarkContext.Provider>,
  );
  const chart = screen.getByRole("img");
  chart.focus();
  fireEvent.keyDown(chart, { key: "ArrowRight" });
  fireEvent.keyDown(chart, { key: "Enter" });
  return document.querySelector(".hv-card")!;
}

it.each(["bar", "pie", "treemap", "funnel"])("asks for the rows without a name when that is what was pressed on a %s", (type) => {
  const card = press(type, { columns: ["rating", "n"], rows: [[null, 9], ["4", 5]] as Row[] });
  expect(card).toHaveTextContent("empty");
  expect(offered).toHaveBeenCalledWith("rating", null, "empty");
});

it.each(["bar", "hbar", "pie", "donut", "treemap", "funnel", "waterfall"])("offers nothing for what the others come to on a %s", (type) => {
  const card = press(type, { columns: ["city", "n"], rows: [["Other", 9], ["Oslo", 5]] as Row[], series: series("n"), rest: "Other" });
  expect(card).toHaveTextContent("Other");
  expect(offered).not.toHaveBeenCalled();
});

it("offers the rows of a month whose others are added together, with the largest of them first", () => {
  const rows = [["2026-01-01", 50, 30], ["2026-02-01", 40, 20]] as Row[];
  const left = { names: ["Moss", "Voss"], rows: [[10, 20], [15, 5]], more: 0 };
  const card = press("bar", { columns: ["month", "Oslo", "Other"], rows, series: series("Oslo", "Other"), grain: "month", split: "city", rest: "Other", left });
  expect(card).toHaveTextContent(/Voss\s*20.*Moss\s*10/);
  expect(offered).toHaveBeenCalledWith("month", "2026-01-01", expect.any(String));
  expect(screen.getByRole("button", { name: "Rows" })).toBeInTheDocument();
});

it("writes a missing name in a chart with several numbers for each", () => {
  const two = [{ name: "n", unit: null, panel: 0, mark: "column" as const, rest: false }, { name: "m", unit: null, panel: 0, mark: "column" as const, rest: false }];
  expect(press("bar", { columns: ["city", "n", "m"], rows: [[null, 9, 2], ["Oslo", 5, 1]] as Row[], series: two })).toHaveTextContent("empty");
  expect(offered).toHaveBeenCalledWith("city", null, "empty");
});
