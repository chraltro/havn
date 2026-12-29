import { describe, expect, it } from "vitest";
import { GRID_COLS, at, nextPlace, placed, readingOrder, sizeOnPage } from "./gridLayout";
// tests/test_dashboard_layout.py reads it too: the server moves things in the same way.
import moves from "../../tests/dashboard_moves.json";

const w = (id, x, y, width, h, locked) => ({ id, position: { x, y, w: width, h }, config: locked ? { locked: true } : {} });
const after = (widgets, id, to) => {
  const moved = new Map(placed(widgets, id, to).map((p) => [p.id, p.position]));
  return Object.fromEntries(widgets.map((v) => { const p = moved.get(v.id) || at(v); return [v.id, [p.x, p.y, p.w, p.h]]; }));
};
const covered = (all) => {
  const b = Object.values(all);
  return b.some((p, i) => b.some((q, j) => i < j && p[0] < q[0] + q[2] && q[0] < p[0] + p[2] && p[1] < q[1] + q[3] && q[1] < p[1] + p[3]));
};

describe("putting a widget somewhere", () => {
  it("changes only that widget where there is room", () => {
    expect(placed([w("a", 1, 1, 8, 4), w("b", 9, 1, 8, 4)], "a", { x: 17, y: 1, w: 8, h: 4 })).toEqual([{ id: "a", position: { x: 17, y: 1, w: 8, h: 4 } }]);
    expect(placed([w("a", 1, 1, 8, 4)], "a", { x: 1, y: 1, w: 8, h: 4 })).toEqual([]);
  });

  it("changes places with the one it is put on", () => {
    expect(after([w("a", 1, 1, 16, 5), w("b", 17, 1, 8, 5)], "a", { x: 9, y: 1, w: 16, h: 5 })).toEqual({ a: [9, 1, 16, 5], b: [1, 1, 8, 5] });
    expect(after([w("a", 1, 1, 24, 5), w("b", 1, 6, 24, 5)], "a", { x: 1, y: 6, w: 24, h: 5 })).toEqual({ a: [1, 6, 24, 5], b: [1, 1, 24, 5] });
  });

  it("moves what is in the way down, and what that lands on", () => {
    expect(after([w("a", 1, 1, 8, 4), w("b", 1, 5, 8, 4), w("c", 9, 5, 8, 4)], "a", { x: 1, y: 1, w: 8, h: 6 }))
      .toEqual({ a: [1, 1, 8, 6], b: [1, 7, 8, 4], c: [9, 5, 8, 4] });
    expect(after([w("a", 1, 1, 8, 4), w("b", 1, 5, 8, 4), w("c", 1, 9, 8, 4)], "a", { x: 1, y: 1, w: 8, h: 6 }))
      .toEqual({ a: [1, 1, 8, 6], b: [1, 7, 8, 4], c: [1, 11, 8, 4] });
  });

  it("leaves a locked widget where it is", () => {
    expect(after([w("a", 1, 1, 8, 4), w("l", 1, 5, 8, 4, true)], "a", { x: 1, y: 6, w: 8, h: 4 })).toEqual({ a: [1, 9, 8, 4], l: [1, 5, 8, 4] });
    expect(after([w("a", 1, 1, 8, 4), w("b", 1, 5, 8, 4), w("l", 1, 9, 8, 4, true)], "a", { x: 1, y: 1, w: 8, h: 5 }).b).toEqual([1, 13, 8, 4]);
  });

  it("never covers anything, wherever something is dropped", () => {
    let seed = 7;
    const r = (n) => { seed = (seed * 48271) % 2147483647; return seed % n; };
    for (let round = 0; round < 400; round++) {
      let widgets = [];
      for (let i = 0; i < 9; i++) {
        const width = 3 + r(12);
        const spot = { x: 1 + r(GRID_COLS - width + 1), y: 1 + r(20), w: width, h: 2 + r(6) };
        widgets.push({ id: `n${i}`, position: { x: 1, y: 100 + i * 10, w: width, h: spot.h }, config: { locked: r(8) === 0 } });
        const moved = new Map(placed(widgets, `n${i}`, spot).map((p) => [p.id, p.position]));
        widgets = widgets.map((v) => ({ ...v, position: moved.get(v.id) || v.position }));
        expect(covered(after(widgets, `n${i}`, at(widgets[i])))).toBe(false);
      }
    }
  });
});

it("ends where the server puts it", () => {
  for (const { places, id, to, locked, now } of moves) {
    const widgets = Object.entries(places).map(([k, position]) => ({ id: k, position, config: { locked: locked.includes(k) } }));
    const moved = new Map(placed(widgets, id, to).map((p) => [p.id, p.position]));
    expect(Object.fromEntries(widgets.map((v) => [v.id, moved.get(v.id) ?? v.position]))).toEqual(now);
  }
});

it("reads from the top, and from the left", () => {
  expect(readingOrder([w("c", 1, 5, 4, 4), w("b", 9, 1, 4, 4), w("a", 1, 1, 4, 4)]).map((v) => v.id)).toEqual(["a", "b", "c"]);
});

describe("a new widget", () => {
  it("stands on a row of its own below everything", () => {
    expect(nextPlace([], 8, 4)).toEqual({ x: 1, y: 1, w: 8, h: 4 });
    expect(nextPlace([w("a", 1, 1, 8, 4)], 24, 6)).toEqual({ x: 1, y: 5, w: 24, h: 6 });
    expect(nextPlace([w("a", 1, 1, 8, 4), w("b", 9, 1, 12, 6)], 8, 4, true)).toEqual({ x: 1, y: 7, w: 8, h: 4 });
  });

  it("stands beside the numbers the page ends with when it is one itself", () => {
    const kpi = { ...w("k", 1, 1, 6, 4), widget_type: "kpi" };
    expect(nextPlace([kpi], 6, 4, true)).toEqual({ x: 7, y: 1, w: 6, h: 4 });
    // A tall one from the row above stands in the way.
    expect(nextPlace([w("a", 7, 1, 18, 8), { ...kpi, position: { x: 1, y: 4, w: 6, h: 4 } }], 6, 4, true)).toEqual({ x: 1, y: 9, w: 6, h: 4 });
  });
});

describe("the size of a widget on the page behind", () => {
  it("is measured on the grid, and is not known without one", () => {
    expect(sizeOnPage({ x: 1, y: 1, w: 12, h: 4 })).toBeNull();
    const grid = document.createElement("div");
    grid.dataset.dashboardColumns = "24";
    Object.defineProperty(grid, "clientWidth", { value: 24 * 40 - 12 + 32 });
    document.body.append(grid);
    expect(sizeOnPage({ x: 1, y: 1, w: 12, h: 4 })).toEqual({ width: 12 * 40 - 12, height: 4 * 76 - 12 });
    grid.dataset.dashboardColumns = "1";
    expect(sizeOnPage({ x: 1, y: 1, w: 12, h: 4 }).width).toBe(24 * 40 - 12);
    grid.remove();
  });
});
