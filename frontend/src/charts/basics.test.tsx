import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import Bars from "./Bars";
import Chart from "./Chart";
import { axisText, periodText, spanText, tickText, valueText } from "./format";
import { niceScale, zeroScale } from "./scale";
import TimeChart, { everyPeriod, type Point } from "./TimeChart";
import type { Row } from "./types";

const plain = (s: string | null | undefined) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
afterEach(cleanup);

describe("scales", () => {
  it("steps by 1, 2 or 5 and lands on round numbers", () => {
    expect(niceScale(0, 97, 5).ticks).toEqual([0, 20, 40, 60, 80, 100]);
    expect(niceScale(0.1, 0.73, 5).ticks).toEqual([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]);
    expect(niceScale(-34, 12, 4).ticks).toEqual([-40, -30, -20, -10, 0, 10, 20]);
  });

  it("keeps a baseline at zero, for all kinds of numbers", () => {
    expect(zeroScale([90, 95]).min).toBe(0);
    expect(zeroScale([-90, -95]).max).toBe(0);
    expect(zeroScale([0, 0])).toMatchObject({ min: 0, max: 1 });
    expect(zeroScale([])).toMatchObject({ min: 0, max: 1 });
    expect(zeroScale(Array.from({ length: 200_000 }, (_, i) => i)).max).toBe(200_000);
  });

  it("tells ticks close together apart", () => {
    expect(axisText("en", 0.25, 0.05)).toBe("0.25");
    expect(axisText("nb", 12.5, 0.5)).toBe("12,5");
    expect(plain(axisText("nb", 1_500_000, 500_000))).toBe("1,5 mill.");
  });
});

describe("dates and numbers", () => {
  it("says a stretch of time in words", () => {
    expect(spanText("nb", "2026-11-01", "2026-12-01")).toBe("november 2026");
    expect(spanText("nb", "2026-01-01", "2026-12-01")).toBe("januar til november 2026");
    expect(spanText("en", "2025-12-01", "2026-12-01")).toBe("December 2025 to November 2026");
    expect(spanText("nb", "2025-01-01", "2026-01-01")).toBe("2025");
    expect(spanText("nb", "2024-01-01", "2026-01-01")).toBe("2024 til 2025");
  });

  it("writes the year on an axis only where it changes", () => {
    expect(tickText("nb", "2026-01-01", "month", "2025-12-01")).toBe("jan 2026");
    expect(tickText("nb", "2026-02-01", "month", "2026-01-01")).toBe("feb");
    expect(tickText("en", "2026-04-01", "quarter", "2026-01-01")).toBe("Q2");
    expect(periodText("nb", "2026-10-01", "quarter")).toBe("4. kvartal 2026");
  });

  it("writes units the way each language does", () => {
    expect(plain(valueText("nb", 12.5, "%"))).toBe("12,5 %");
    expect(valueText("en", 12.5, "%")).toBe("12.5%");
  });
});

const YEAR: Point[] = [
  ["2026-07-01", 40],
  ["2026-08-01", null],
  ["2026-09-01", -10],
  ["2026-10-01", null],
  ["2026-11-01", 25],
];
const chart = (over = {}) => (
  <TimeChart points={YEAR} form="columns" grain="month" name="Omsetning" locale="nb" {...over} />
);

describe("periods nobody has a number for", () => {
  it("are gaps, for every length of time", () => {
    expect(everyPeriod([["2026-05-01 00:00:00", 1], ["2026-08-01 00:00:00", 2]], "month")).toEqual([
      ["2026-05-01 00:00:00", 1], ["2026-06-01", null], ["2026-07-01", null], ["2026-08-01 00:00:00", 2]]);
    expect(everyPeriod([["2025-10-01", 1], ["2026-04-01", 2]], "quarter").map((p) => p[0])).toEqual(["2025-10-01", "2026-01-01", "2026-04-01"]);
    expect(everyPeriod([["2025-12-29", 1], ["2026-01-12", 2]], "week").map((p) => p[0])).toEqual(["2025-12-29", "2026-01-05", "2026-01-12"]);
  });

  it("are left alone when the dates do not follow the calendar", () => {
    const odd: Point[] = [["2026-01-01", 1], ["2026-02-15", 2], ["2026-04-01", 3]];
    expect(everyPeriod(odd, "month")).toBe(odd);
    expect(everyPeriod(odd)).toBe(odd);
  });
});

describe("a chart over time", () => {
  it("says what it shows, and holds the numbers as a table", () => {
    render(chart());
    expect(screen.getByRole("img")).toHaveAccessibleName("Omsetning, juli 2026 til november 2026. Høyest er 40 (juli 2026).");
    const rows = screen.getAllByRole("row").map((r) => plain(r.textContent));
    expect(rows).toContain("september 2026−10");
    expect(rows).toContain("august 2026ingen tall");
  });

  it("draws negative numbers down from zero and leaves gaps open", () => {
    const { container } = render(chart());
    const marks = [...container.querySelectorAll(".hv-mark")];
    expect(marks).toHaveLength(3);
    const zero = Number(container.querySelector(".hv-axis")!.getAttribute("y1"));
    expect(Number(marks[1].getAttribute("d")!.match(/^M\S+ ([\d.]+)/)![1])).toBeCloseTo(zero);
  });

  it("puts a dot on a number that stands alone on a line", () => {
    const { container } = render(chart({ form: "line" }));
    expect(container.querySelectorAll(".hv-dot")).toHaveLength(3);
    expect(container.querySelector(".hv-line")!.getAttribute("d")).not.toContain("L");
  });

  it("sets the months the page is about apart from the rest", () => {
    const { container } = render(chart({ marked: { start: "2026-09-01", end: "2026-12-01" } }));
    expect(container.querySelectorAll(".hv-mark.hv-quiet")).toHaveLength(1);
  });

  it("is read with the arrow keys", () => {
    const { container } = render(chart());
    const svg = screen.getByRole("img");
    const tip = () => plain(container.querySelector(".hv-tip")?.textContent);
    fireEvent.keyDown(svg, { key: "ArrowLeft" });
    expect(tip()).toBe("25november 2026");
    fireEvent.keyDown(svg, { key: "ArrowLeft" });
    expect(tip()).toBe("ingen talloktober 2026");
    fireEvent.keyDown(svg, { key: "Home" });
    expect(tip()).toBe("40juli 2026");
    fireEvent.blur(svg);
    expect(tip()).toBe("");
  });

  it("says so when there is nothing to draw", () => {
    render(chart({ points: [["2026-11-01", null]] }));
    expect(screen.getByText("Ingen data")).toBeInTheDocument();
  });
});

describe("bars per name", () => {
  it("draws from a common zero, below it too", () => {
    const { container } = render(<Bars name="Resultat" locale="en" rows={[["A", 30], [null, 10], ["B", -10]]} />);
    const bars = [...container.querySelectorAll<HTMLElement>(".hv-bar-track > span")];
    expect(bars.map((b) => [b.style.left, b.style.width])).toEqual([["25%", "75%"], ["25%", "25%"], ["0%", "25%"]]);
    expect(screen.getAllByRole("listitem")[1]).toHaveTextContent("empty10");
  });
});

describe("a pie of one slice", () => {
  const drawn = (type: string, rows: Row[]) => {
    const { container } = render(<Chart type={type} columns={["customer", "revenue"]} rows={rows} name="Revenue" />);
    const seen = [...container.querySelectorAll(".hv-slice")].map((p) => p.getAttribute("d")!);
    const key = container.querySelector(".hv-keys")?.textContent;
    cleanup();
    return { seen, key };
  };

  it("keeps the hole of a donut, and says whose it is", () => {
    const { seen, key } = drawn("donut", [["Al", 5]]);
    expect(seen).toHaveLength(1);
    // The ring and the hole are a whole circle each, and the hole goes the other way.
    expect(seen[0].match(/M/g)).toHaveLength(2);
    expect(seen[0]).toMatch(/0 1 1 .*0 1 0 /);
    expect(key).toContain("Al");
    expect(drawn("pie", [["Al", 5]]).seen[0].match(/M/g)).toHaveLength(1);
  });

  it("keeps its colour when a filter takes the others away", () => {
    const at = (rows: Row[], config = {}) => <Chart type="pie" columns={["customer", "revenue"]} rows={rows} name="Revenue" config={config} />;
    const colors = (c: HTMLElement) => [...c.querySelectorAll<SVGElement>(".hv-slice")].map((s) => s.style.getPropertyValue("--hv-c"));
    const { container, rerender } = render(at([["Bo", 9], ["Al", 5]], { byName: true }));
    const [, al] = colors(container);
    expect(al).toBeTruthy();
    rerender(at([["Al", 5]], { byName: true }));
    expect(colors(container)).toEqual([al]);
    cleanup();
    expect(colors(render(at([["Al", 5]], { seriesColors: { Al: "#123456" } })).container)).toEqual(["#123456"]);
  });

  it("draws a slice of nearly everything as an arc from one place to another", () => {
    const [large] = drawn("donut", [["Al", 99_995], ["Bo", 5]]).seen;
    const [from, to] = [/^M([\d.]+ [\d.]+)/, /0 1 1 ([\d.]+ [\d.]+)/].map((r) => r.exec(large)![1]);
    expect(from).not.toBe(to);
  });
});
