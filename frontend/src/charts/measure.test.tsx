import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import Opening from "../simple/parts/Opening";
import Chart from "./Chart";
import { svgMarkup } from "./export";
import { measureOf, saidIn } from "./measure";
import type { Row } from "./types";
import WidgetChart from "./WidgetChart";

afterEach(cleanup);
const line = (box: HTMLElement) => box.querySelector(".hv-measure")?.textContent ?? null;
const cities: Row[] = [["Kristiansand", 12], ["Stavanger", 9], ["Bodø", 4]];

describe("what a chart measures", () => {
  it("is said where the title does not say it", () => {
    expect(measureOf({ label: "Letters in the name", title: "Longest city names" })).toBe("Letters in the name");
    expect(measureOf({ label: "Revenue", title: "Revenue per city" })).toBeUndefined();
    expect(measureOf({ label: "Omsetning", title: "Omsetningen per by" })).toBeUndefined();
    expect(measureOf({ label: "Sum", title: "Summer sales" })).toBe("Sum");
    expect(measureOf({ label: null, title: "Longest city names" })).toBeUndefined();
  });

  it("has its unit until something beside the chart has said it", () => {
    expect(measureOf({ label: "Revenue", unit: "kr", title: "Best customers" })).toBe("Revenue (kr)");
    expect(measureOf({ label: "Revenue", unit: "kr", title: "Revenue per city" })).toBe("Revenue (kr)");
    expect(measureOf({ label: "Revenue", unit: "kr", title: "Revenue per city", unitSaid: true })).toBeUndefined();
    expect(measureOf({ label: "Revenue (kr)", unit: "kr", title: "Best customers" })).toBe("Revenue (kr)");
    expect(measureOf({ label: "Margin", unit: "%", title: "Margin per city" })).toBeUndefined();
    expect(measureOf({ label: "Letters", unit: "letters", title: "Longest names" })).toBe("Letters");
  });

  it("reads names with signs in them", () => {
    expect(saidIn("Cost (%) per lift", "Cost (%)")).toBe(true);
    expect(saidIn("Årsresultat", "Resultat")).toBe(false);
  });

  it.each(["hbar", "pie", "donut", "treemap", "funnel", "waterfall", "sparkline"])("stands over a %s of one number", (type) => {
    const { container } = render(<Chart type={type} columns={["city", "Letters in the name"]} rows={cities} name="Longest city names" />);
    expect(line(container)).toBe("Letters in the name");
  });

  it.each(["bar", "line", "area", "combo", "boxplot"])("is not said again at the axis of a %s that has it above", (type) => {
    const { container } = render(<Chart type={type} columns={["city", "Name length (characters)"]} rows={cities} measure="Name length (characters)" name="Longest city names" />);
    expect(container.textContent!.split("Name length (characters)").length - 1 - container.querySelectorAll(".hv-sr th").length).toBeLessThanOrEqual(1);
    expect([...container.querySelectorAll("svg .hv-title")].map((t) => t.textContent)).not.toContain("Name length (characters)");
  });

  it.each(["bar", "line", "area", "stacked"])("is at the axis of a %s and not said twice", (type) => {
    const { container } = render(<Chart type={type} columns={["city", "Letters in the name"]} rows={cities} name="Longest city names" />);
    expect(line(container)).toBeNull();
    expect(container.querySelector("svg .hv-title")?.textContent).toBe("Letters in the name");
  });

  it("leaves several numbers to the legend, and an axis title to whoever wrote it", () => {
    const two = cities.map(([c, v]) => [c, v, v] as Row);
    expect(line(render(<Chart type="hbar" columns={["city", "Sales", "Cost"]} rows={two} name="Cities" />).container)).toBeNull();
    expect(line(render(<Chart type="hbar" columns={["city", "Sales"]} rows={cities} name="Cities" config={{ xAxisLabel: "Kroner" }} />).container)).toBeNull();
  });

  it.each(["bar", "stacked", "line", "hbar"])("is said of a %s whose series are names", (type) => {
    const rows: Row[] = ["Oslo", "Bergen"].flatMap((c) => [[c, "Shop", 3], [c, "Web", 5]] as Row[]);
    const { container } = render(<WidgetChart type={type} name="Channels" data={{ columns: ["city", "channel", "net_sales"], rows }} />);
    expect(line(container)).toBe("Net sales");
  });

  it("is what a saved answer calls it, on its list of bars and in its split", () => {
    const bars = render(<WidgetChart type="hbar" name="Best cities" data={{ columns: ["city", "rev"], rows: cities, labels: { rev: "Revenue" }, label: "Revenue", unit: "kr", usual: true }} />);
    expect(line(bars.container)).toBe("Revenue (kr)");
    const shares = render(<WidgetChart type="stacked100" name="Channels" data={{ columns: ["city", "Shop", "Web"], rows: [["Oslo", 1, 2]], series: ["Shop", "Web"].map((name) => ({ name, unit: "kr", panel: 0, mark: "stack" as const })), label: "Revenue", unit: "kr", split: "channel" }} />);
    expect(shares.container.textContent).toContain("Revenue, share in per cent");
    const split = render(<WidgetChart type="stacked" name="Channels" data={{ columns: ["city", "Shop", "Web"], rows: [["Oslo", 1, 2], ["Bergen", 3, 4]], series: ["Shop", "Web"].map((name) => ({ name, unit: "kr", panel: 0, mark: "stack" as const })), label: "Revenue", unit: "kr", split: "channel" }} />);
    expect(line(split.container)).toBe("Revenue (kr)");
  });

  it("goes with the drawing when it is saved as a picture", () => {
    const { container } = render(<Chart type="hbar" columns={["city", "Letters in the name"]} rows={cities} name="Longest city names" />);
    const without = render(<Chart type="hbar" columns={["city", "Letters in the name"]} rows={cities} name="Letters in the name, by city" />);
    const [saved, plain] = [container, without.container].map((box) => svgMarkup(box.querySelector("svg")!));
    expect(saved.text).toContain(">Letters in the name</text>");
    expect(saved.height).toBeGreaterThan(plain.height);
  });

  it("does not count others beside a chart that has them all", () => {
    const of = { rows: [{ label: "Kristiansand", value: 12, text: "12" }], about: "Letters", rest: "6 others.", total: null, where: "As of 29 December 2026." };
    const { container, rerender } = render(<Opening of={of} label="Longest city names" bare />);
    expect(container.textContent).toBe("As of 29 December 2026.");
    rerender(<Opening of={of} label="Longest city names" />);
    expect(container.textContent).toContain("6 others. As of 29 December 2026.");
  });
});
