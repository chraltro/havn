import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import SavedChart from "./SavedChart";
import Card, { ChartActions, placeOf, standsAt } from "./Card";
import type { ChartConfig, Row } from "./types";

const plain = (s: string | null | undefined) => (s ?? "").replace(/[\u00a0\u202f]/g, " ");
afterEach(cleanup);

const cities: Row[] = [["Oslo", 50], ["Moss", 30], ["Bodø", 15], ["Voss", 5]];
const show = (type: string, config: Record<string, unknown> = {}, rows = cities, columns = ["city", "n"]) =>
  render(<SavedChart type={type} columns={columns} rows={rows} config={config as ChartConfig} name="Sales" />);
const card = () => document.querySelector(".hv-card");

/** Steps to a place in the chart with the keyboard and presses it: jsdom gives marks no place to point at. */
const press = (steps: number) => {
  const chart = screen.getByRole("img");
  chart.focus();
  for (let i = 0; i < steps; i++) fireEvent.keyDown(chart, { key: "ArrowRight" });
  fireEvent.keyDown(chart, { key: "Enter" });
};

describe("a mark that was pressed", () => {
  it("lets go of a card when the page is moved away from it, but not of one opened from the keyboard", () => {
    let top = 100;
    const at = () => ({ x: 50, y: top, top, bottom: top + 10, left: 40, right: 60 }) as never;
    const onClose = vi.fn();
    const owner = { current: document.body };
    const props = { stop: { title: "Oslo", lines: [] } as never, at, owner, locale: "nb" as const, onClose };
    const { unmount } = render(<Card {...props} focus={false} />);
    top = 60;
    fireEvent.scroll(window);
    expect(onClose).not.toHaveBeenCalled();
    top = 20;
    fireEvent.scroll(window);
    expect(onClose).toHaveBeenCalled();
    unmount();
    onClose.mockClear();
    render(<Card {...props} focus />);
    top = 300;
    fireEvent.scroll(window);
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each(["donut", "pie", "treemap", "bar", "funnel"])("keeps its name and its number on a %s until something else is pressed", (type) => {
    show(type);
    press(1);
    expect(plain(card()?.textContent)).toMatch(/Oslo.*50/);
    fireEvent.click(document.body);
    expect(card()).toBeNull();
  });

  it("has one label for a finger, whether it taps, stays or slides, and the small one for a mouse", () => {
    show("bar");
    const chart = screen.getByRole("img");
    chart.getBoundingClientRect = () => ({ left: 0, top: 0, right: 680, bottom: 240, width: 680, height: 240, x: 0, y: 0 }) as DOMRect;
    const [tip, touch] = [() => document.querySelector(".hv-tip"), { pointerType: "touch", clientY: 120 }];
    fireEvent.pointerMove(chart, { pointerType: "mouse", clientX: 120, clientY: 120 });
    expect(tip()).not.toBeNull();
    fireEvent.pointerLeave(chart);
    fireEvent.pointerDown(chart, { ...touch, clientX: 120 });
    expect([tip(), card()]).toEqual([null, null]);
    fireEvent.pointerUp(chart, touch);
    fireEvent.click(chart, { clientX: 120, clientY: 120 });
    expect(plain(card()?.textContent)).toMatch(/Oslo.*50/);
    fireEvent.pointerDown(chart, { ...touch, clientX: 120 });
    fireEvent.pointerMove(chart, { ...touch, clientX: 640 });
    expect(tip()).toBeNull();
    expect(plain(card()?.textContent)).toMatch(/Voss.*5/);
    fireEvent.pointerUp(chart, touch);
    fireEvent.click(chart, { clientX: 640, clientY: 120 });
    expect(plain(card()?.textContent)).toMatch(/Voss.*5/);
  });

  it("is not marked on paper, so that the same page printed twice is the same", () => {
    const { container } = show("bar");
    const drawn = () => container.querySelector("svg")!.innerHTML;
    const plainly = drawn();
    press(2);
    expect(drawn()).not.toBe(plainly);
    fireEvent(window, new Event("beforeprint"));
    expect(drawn()).toBe(plainly);
    expect(card()).toBeNull();
    fireEvent(window, new Event("afterprint"));
    expect(card()).not.toBeNull();
  });

  it("says how much of the whole it is", () => {
    show("donut");
    press(1);
    expect(plain(card()?.textContent)).toContain("50.0%");
  });

  it("opens what the others are made of", () => {
    show("donut", { rows: 2 });
    press(3);
    expect(plain(card()?.textContent)).toMatch(/Other.*20.*Bodø.*15.*Voss.*5/);
  });

  it("offers what the page can do with it", () => {
    const run = vi.fn();
    render(
      <ChartActions.Provider value={() => [{ label: "Open the answer", run }]}>
        <SavedChart type="donut" columns={["city", "n"]} rows={cities} config={{}} name="Sales" />
      </ChartActions.Provider>,
    );
    press(1);
    fireEvent.click(screen.getByRole("button", { name: "Open the answer" }));
    expect(run).toHaveBeenCalled();
  });

  it("leaves out the names that have no number there", () => {
    const rows: Row[] = [["a", "A1", 5], ["a", "A2", 4], ["b", "B1", 3], ["b", "B2", 2], ["b", "B3", 1]];
    show("stacked", { columnEncoding: { x: "area", y: "n", color: "who" } }, rows, ["area", "who", "n"]);
    press(1);
    const said = plain(card()?.textContent);
    expect(said).toMatch(/A1.*5.*A2.*4/);
    expect(said).not.toMatch(/B1|no number/i);
  });
});

it("draws the others grey, or in the colour they were given", () => {
  const { container, unmount } = show("donut", { rows: 2 });
  expect(container.innerHTML).toContain("var(--hv-rest)");
  unmount();
  expect(show("donut", { rows: 2, seriesColors: { Andre: "#aa0000" } }).container.innerHTML).toContain("#aa0000");
});

describe("a chart of a query", () => {
  it("says the share of numbers that are parts of one sum, of all of them and not only those shown", () => {
    render(<SavedChart type="bar" columns={["city", "n"]} rows={cities} adds={["n"]} config={{ rows: 2 }} name="Sales" />);
    press(2);
    expect(plain(card()?.textContent)).toContain("30.0%");
  });

  it("says none where they are not", () => {
    show("bar");
    press(1);
    expect(plain(card()?.textContent)).not.toContain("%");
  });

  it("keeps the rows as they are for a type without series, whatever another type was given", () => {
    const rows: Row[] = [["2026-01-01", "a", 1], ["2026-01-01", "b", 2], ["2026-02-01", "a", 3], ["2026-02-01", "b", 4]];
    const encoding = { columnEncoding: { x: "month", y: "n", color: "who" } };
    const { container, unmount } = show("heatmap", encoding, rows, ["month", "who", "n"]);
    expect(container.querySelectorAll(".hv-cell").length).toBeGreaterThanOrEqual(4);
    unmount();
    show("donut", encoding, rows, ["month", "who", "n"]);
    press(1);
    expect(plain(card()?.textContent)).toMatch(/3 ?\(?.*30\.0%/);
  });
});

it("the card stands clear of a low chart, so that the next press is on the chart", () => {
  const chart = { top: 300, bottom: 500 };
  const mark = { top: 380, bottom: 396 };
  // Over it, under it where there is no room over it, and as little on it as can be when neither has room.
  expect(placeOf(mark, chart, 120, 800)).toBe(170);
  expect(placeOf(mark, { top: 100, bottom: 300 }, 120, 800)).toBe(310);
  expect(placeOf(mark, chart, 350, 800)).toBe(8);
  // In a high chart it stands by its mark.
  expect(placeOf({ top: 380, bottom: 396 }, { top: 100, bottom: 700 }, 120, 800)).toBe(250);
});

it("stands beside a mark near the top of a high chart, and not over the heading", () => {
  const [chart, card, screen] = [{ top: 500, bottom: 900 }, { wide: 330, tall: 220 }, { wide: 1920, high: 1080 }];
  expect(standsAt({ x: 170, top: 600, bottom: 616, aside: 32 }, chart, card, screen)).toEqual({ left: 202, top: 500 });
  // At the right edge it is on the other side, and lower down it is over the mark as before.
  expect(standsAt({ x: 1800, top: 600, bottom: 616, aside: 32 }, chart, card, screen).left).toBe(1438);
  expect(standsAt({ x: 170, top: 800, bottom: 816, aside: 32 }, chart, card, screen)).toEqual({ left: 8, top: 570 });
  // A low chart is left in sight where there is room under it.
  const low = { top: 500, bottom: 800 };
  expect(standsAt({ x: 170, top: 600, bottom: 616, aside: 32 }, low, card, { wide: 1920, high: 1080 }).top).toBe(810);
  expect(standsAt({ x: 170, top: 600, bottom: 616, aside: 32 }, low, card, { wide: 1920, high: 900 })).toEqual({ left: 202, top: 500 });
  // A bar that lies down has no side to stand on.
  expect(standsAt({ x: 700, top: 520, bottom: 540 }, chart, card, screen).top).toBe(550);
});
