import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import WidgetFigure, { WidgetNotes, figureText } from "./WidgetFigure";

const CHART = { widget_type: "chart", chart_type: "combo" };
const TILE = {
  form: "combo", unit: null, grain: "month", in_period: true, from: "2026-01-01", to: "2027-01-01", change: null, covers: null,
  figure: { value: 1961315.65, also: [{ label: "Revenue this year", value: 17413421, unit: null }], unfinished: { at: "2026-12-01", until: null } },
};

describe("the number over a saved answer", () => {
  it("is there with its dates, the numbers beside it and what is missing, as in the simple view", () => {
    render(<><WidgetFigure widget={CHART} tile={TILE} /><WidgetNotes widget={CHART} tile={TILE} /></>);
    expect(screen.getByText("1,961,316")).toBeInTheDocument();
    expect(screen.getByText("2026")).toBeInTheDocument();
    expect(screen.getByText("Revenue this year: 17,413,421.")).toBeInTheDocument();
    expect(screen.getByText("December 2026 is not finished yet.")).toBeInTheDocument();
  });

  it("is what the names that are shown come to, and says what all of them are", () => {
    const tile = { ...TILE, form: "bars", figure: { value: 100, of: { kind: "listed", value: 80, count: 10, of: 37, order: "desc", ends: null } } };
    expect(figureText({ ...CHART, chart_type: "hbar" }, tile)).toMatchObject({ value: "80", more: "In all: 100." });
  });

  it("says once that it is a sum of the names and of the months", () => {
    const figure = { value: 100, over: "sum", of: { kind: "all", adds: true, value: 100, count: 3, of: 3, order: "desc", ends: null } };
    expect(figureText({ ...CHART, chart_type: "hbar" }, { ...TILE, form: "bars", figure }).span).toBe("in total, 2026");
  });

  it("says which names the chart has when it does not have them all", () => {
    render(<WidgetNotes widget={{ ...CHART, chart_type: "pie" }} tile={{ ...TILE, form: "pie", top: "The 6 largest of 46." }} />);
    expect(screen.getByText("The 6 largest of 46.")).toBeInTheDocument();
  });

  it("can be taken away", () => {
    expect(figureText({ ...CHART, config: { showFigure: false } }, TILE)).toBeNull();
  });

  it("is not on a widget that says its number itself, or has its own SQL", () => {
    expect(figureText({ widget_type: "kpi" }, TILE)).toBeNull();
    expect(figureText({ ...CHART, chart_type: "gauge" }, TILE)).toBeNull();
    expect(figureText(CHART, undefined)).toBeNull();
    expect(render(<WidgetNotes widget={CHART} />).container.innerHTML).toBe("");
  });
});

describe("the line beside the figure", () => {
  it("ends one sentence before the next begins", () => {
    const tile = { form: "bars", unit: null, change: { kind: "before", percent: 6.5, now: ["2026-11-01", "2026-12-01"], then: ["2026-10-01", "2026-11-01"] }, grain: "month", figure: { value: 164, also: [{ label: "Wait", value: 1.02, unit: "hours", of: null }] } };
    const { more } = figureText({ widget_type: "chart", config: {} }, tile);
    expect(more).toMatch(/\S\. Wait: 1\.02/);
  });
});
