import { describe, expect, it } from "vitest";
import { bands, rowsOver, sheetsOf, widthFor, type Cell } from "./sheets";

const cell = (id: string, x: number, y: number, w: number, h: number, words = false): Cell => ({ id, place: { x, y, w, h }, words });
const A4 = { width: 1047, height: 663 };
const ids = (cells: Cell[]) => cells.map((c) => c.id);

describe("a dashboard on sheets of paper", () => {
  it("keeps what stands beside each other together, and closes empty rows", () => {
    const found = bands([cell("low", 1, 9, 24, 3), cell("tall", 1, 1, 12, 6), cell("top", 13, 1, 12, 2), cell("under", 13, 3, 12, 4)]);
    expect(found.map((b) => [ids(b.cells), b.rows])).toEqual([[["tall", "top", "under"], 6], [["low"], 3]]);
    expect(found[1].cells[0].place.y).toBe(1);
  });

  it("puts everything on one sheet that is as large as the paper", () => {
    const cells = Array.from({ length: 8 }, (_, i) => cell(`${i}`, 1, 1 + i * 5, 24, 5));
    const width = widthFor(40, A4, false);
    const [sheet, ...more] = sheetsOf(cells, A4, width, false);
    expect(more).toEqual([]);
    expect(sheet.cells).toHaveLength(8);
    expect((sheet.rows * sheet.pitch - 12) * (A4.width / width)).toBeLessThanOrEqual(A4.height + 0.01);
  });

  it("splits no row over two readable sheets, and leaves nothing alone on the last", () => {
    const cells = [cell("figures", 1, 1, 24, 2), ...Array.from({ length: 4 }, (_, i) => cell(`${i}`, 1, 3 + i * 5, 24, 5))];
    const sheets = sheetsOf(cells, A4, widthFor(22, A4, true), true);
    expect(sheets.map((s) => ids(s.cells))).toEqual([["figures", "0", "1"], ["2", "3"]]);
  });

  it("does not end a sheet with words about what is on the next", () => {
    const cells = [cell("a", 1, 1, 24, 9), cell("words", 1, 10, 24, 2, true), cell("b", 1, 12, 24, 9)];
    expect(sheetsOf(cells, A4, widthFor(20, A4, true), true).map((s) => ids(s.cells))).toEqual([["a"], ["words", "b"]]);
  });
});

describe("a table over sheets", () => {
  it("has every row once, and the total has room after the last", () => {
    const parts = rowsOver(Array(60).fill(20), 300, 500, 20);
    expect(parts[0]).toEqual([0, 15]);
    expect(parts.flatMap(([a, b]) => Array.from({ length: b - a }, (_, i) => a + i))).toEqual(Array.from({ length: 60 }, (_, i) => i));
    const [from, to] = parts[parts.length - 1];
    expect((to - from) * 20 + 20).toBeLessThanOrEqual(500);
  });

  it("does not leave one row alone on the last", () => {
    expect(rowsOver(Array(26).fill(20), 500, 500, 0)).toEqual([[0, 23], [23, 26]]);
  });
});
