import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { fakeMap } from "../test/places";
import { askOf } from "./geo";
import type { Input } from "./plot";
import SavedChart, { type SavedConfig } from "./SavedChart";
import { analyzeColumns } from "./columns";
import type { Row } from "./types";

vi.mock("./geo", async (whole) => ({ ...(await whole<typeof import("./geo")>()), useMapOf: fakeMap }));
afterEach(cleanup);

const TOWNS: Row[] = [["Oslo", 1200], ["Bergen", 300], ["Voss", 100], ["Atlantis", 7]];
const draw = (rows: Row[], config: SavedConfig = {}, more: object = {}, columns = ["city", "sales"]) =>
  render(<SavedChart type="map" columns={columns} rows={rows} config={config} name="Sales" print={600} height={300} {...more} />).container;
const circles = (box: Element) => [...box.querySelectorAll("circle.hv-point")].map((c) => Number(c.getAttribute("r")));

test("a town is a circle as large as its number, and one that is no place is named under the map", () => {
  const box = draw(TOWNS);
  const [oslo, bergen, voss] = circles(box);
  expect(circles(box)).toHaveLength(3);
  expect(oslo).toBeGreaterThan(bergen);
  expect(bergen).toBeGreaterThan(voss);
  expect(box.textContent).toContain("Not on the map: Atlantis (7).");
  expect(box.textContent).toContain("Natural Earth");
});

test("what has no place at all is not lost without a word", () => {
  expect(draw([...TOWNS.slice(0, 2), [null, 90], [null, 9]]).textContent).toContain("Not on the map: empty (99).");
});

test("the numbers of towns in the same county are added together", () => {
  const box = draw(TOWNS, { mapBy: "region" });
  expect(box.querySelectorAll("path.hv-place")).toHaveLength(2);
  expect(box.querySelector("table")!.textContent).toMatch(/region:46\s*400/);
});

test("an area inside a larger one lies on top of it, whichever number is larger", () => {
  const box = draw([["Nordics", 900], ["Europe", 200]], { mapBy: "continent" });
  const widths = [...box.querySelectorAll("path.hv-place")].map((p) => p.getAttribute("d")!.match(/M(\d+) \d+L(\d+)/)!).map(([, a, b]) => Number(b) - Number(a));
  expect(widths).toEqual([480, 120]);
});

test("averages in one county are not added together", () => {
  expect(draw(TOWNS, { mapBy: "region" }, {}, ["city", "average_price"]).textContent).toContain("cannot be added up");
});

test("says so when none of the names is a place", () => {
  expect(draw([["Atlantis", 7], ["Eldorado", 3]]).textContent).toContain("None of these was found on the map: Atlantis, Eldorado.");
});

test("names are left out when somebody has taken them off, and have their numbers when those are asked for", () => {
  const names = (box: Element) => [...box.querySelectorAll("text.hv-name")].map((t) => t.textContent);
  expect(names(draw(TOWNS))).toContain("Oslo");
  cleanup();
  expect(names(draw(TOWNS, { mapNames: false }))).toEqual([]);
  cleanup();
  expect(names(draw(TOWNS, { showDataLabels: true })).join()).toMatch(/Oslo 1\.2K/);
});

test("the place that is pressed can be opened", () => {
  const picked = vi.fn();
  draw(TOWNS, {}, { onPick: picked });
  const chart = screen.getByRole("img");
  chart.focus();
  fireEvent.keyDown(chart, { key: "ArrowRight" });
  fireEvent.keyDown(chart, { key: "Enter" });
  expect(picked).toHaveBeenCalled();
  expect(picked.mock.calls[0][0]).toBe("city");
});

test("latitude and longitude place the rows, and the country beside a town tells which one it is", () => {
  const ask = (columns: string[], rows: Row[], more: Partial<Input> = {}) =>
    askOf({ columns, rows, cols: analyzeColumns(columns, rows), config: {}, x: 0, y: [columns.length - 1], ...more } as Input)!;
  const placed = ask(["store", "lat", "lon", "sales"], [["A", 59.9, 10.7, 5]]);
  expect(JSON.parse(placed.body)).toMatchObject({ names: ["A"], points: [[59.9, 10.7]] });
  expect(placed.value).toBe(3);
  const within = ask(["city", "country", "sales"], [["Paris", "US", 1], ["Paris", "FR", 2]]);
  expect(JSON.parse(within.body)).toMatchObject({ names: ["Paris", "Paris"], within: ["US", "FR"], column: "city" });
  expect(ask(["month", "sales"], [["2026-01-01", 5]])).toBeNull();
});
