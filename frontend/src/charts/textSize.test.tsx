import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import Bars from "./Bars";
import Chart from "./Chart";
import SavedChart from "./SavedChart";
import SeriesChart from "./SeriesChart";
import { textScale } from "./style";
import TimeChart from "./TimeChart";
import type { ChartConfig } from "./types";

afterEach(cleanup);

const COLUMNS = ["group", "income", "cost"];
const ROWS = [
  ["North", 120, 80],
  ["South", 90, 60],
];

/** The size the drawing's text has, and what the text beside the drawing is scaled by. */
function sizes(container: HTMLElement) {
  const figure = container.querySelector<HTMLElement>("figure.hv-chart")!;
  const svg = container.querySelector<SVGSVGElement>("svg");
  return { text: svg ? parseFloat(svg.style.fontSize) : null, beside: Number(figure.style.getPropertyValue("--hv-scale") || 1) };
}
const labels = (container: HTMLElement) => [...container.querySelectorAll("svg text[font-size]")].map((t) => Number(t.getAttribute("font-size")));

const bar = (config?: ChartConfig) => render(<Chart type="bar" columns={COLUMNS} rows={ROWS} config={config} name="Sales" />).container;

describe("the size of a chart's text", () => {
  it("is larger with large text and smaller with small text than without", () => {
    const usual = sizes(bar());
    const large = sizes(bar({ textSize: "large" }));
    const small = sizes(bar({ textSize: "small" }));
    expect(usual).toEqual({ text: 12.5, beside: 1 });
    expect(large.text).toBeGreaterThan(usual.text!);
    expect(small.text).toBeLessThan(usual.text!);
    expect(large).toEqual({ text: 12.5 * 1.25, beside: 1.25 });
    expect(small).toEqual({ text: 12.5 * 0.85, beside: 0.85 });
  });

  it("scales the size a page asks for, and the numbers at the marks with it", () => {
    expect(sizes(render(<Chart type="bar" columns={COLUMNS} rows={ROWS} config={{ textSize: "large" }} text={20} />).container).text).toBe(25);
    const usual = labels(bar({ showDataLabels: true }));
    const large = labels(bar({ showDataLabels: true, textSize: "large" }));
    expect(usual.length).toBeGreaterThan(0);
    expect(large).toHaveLength(usual.length);
    large.forEach((size, i) => expect(size).toBeCloseTo(usual[i] * 1.25));
  });

  it("is the usual size for anything but small and large", () => {
    for (const size of [null, undefined, "", "normal", "giant", 0, "toString"]) expect(textScale(size)).toBe(1);
    // A number is a size in points: 9 of them are 12 pixels.
    expect(textScale(9) * 12.5).toBeCloseTo(12);
    expect(sizes(bar({ textSize: "giant" as never }))).toEqual({ text: 12.5, beside: 1 });
    expect(sizes(bar({ textSize: null }))).toEqual({ text: 12.5, beside: 1 });
  });

  it("holds for a saved widget's chart, a chart over time and one of several series", () => {
    const config: ChartConfig = { textSize: "large" };
    const saved = render(<SavedChart type="line" columns={COLUMNS} rows={ROWS} config={config} name="Sales" />).container;
    const time = render(<TimeChart points={[["2026-01-01", 1], ["2026-02-01", 2]]} form="line" grain="month" name="Sales" locale="en" config={config} />).container;
    const series = render(
      <SeriesChart rows={[["2026-01-01", 1, 2], ["2026-02-01", 2, 3]]} series={[{ name: "Income", panel: 0, mark: "column" }, { name: "Cost", panel: 0, mark: "line" }]} grain="month" name="Sales" locale="en" config={config} />,
    ).container;
    for (const container of [saved, time, series]) expect(sizes(container)).toEqual({ text: 15.625, beside: 1.25 });
    // The key to the colours stands in the frame the scale is set on.
    expect(series.querySelector("figure.hv-chart .hv-keys li")).not.toBeNull();
  });

  it("holds for lying bars, which are a list and not a drawing", () => {
    const bars = (textSize?: ChartConfig["textSize"]) => render(<Bars name="Sales" locale="en" rows={[["North", 30], ["South", 10]]} textSize={textSize} />).container;
    expect(sizes(bars()).beside).toBe(1);
    expect(sizes(bars("large")).beside).toBe(1.25);
    expect(sizes(bars("small")).beside).toBe(0.85);
  });
});
