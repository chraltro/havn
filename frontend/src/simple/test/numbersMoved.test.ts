import { describe, expect, it } from "vitest";
import { numbersMoved, type Standing } from "../numbersMoved";
import type { Table } from "../types";

const owed = (rows: any[][], count = rows.length): Table => ({
  columns: [{ name: "customer", type: "VARCHAR" }, { name: "owed", type: "DOUBLE", label: "Utestående", adds: true }], rows, row_count: count, truncated: false,
});
const one = (over: Partial<Standing>): Standing => ({ id: "a", title: "Kundefordringer", ...over });
const said = (before: Partial<Standing>, now: Partial<Standing>) => Object.values(numbersMoved("nb", [one(before)], [one(now)])).flat();
const plain = (x: string[]) => x.map((s) => s.replace(/[\u00a0\u202f]/g, " "));

describe("what is another number than before", () => {
  it("names the number, from what and to what", () => {
    expect(plain(said({ value: 1937722.26, unit: "kr" }, { value: 1966746.86, unit: "kr" }))).toEqual(["Kundefordringer: 1 937 722 kr er blitt 1 966 747 kr."]);
    // Whole they would look alike.
    expect(plain(said({ value: 100000.1, unit: "kr" }, { value: 100000.3, unit: "kr" }))).toEqual(["Kundefordringer: 100 000,10 er blitt 100 000,30."]);
  });

  it("says when only rows went, and the sum is the same", () => {
    expect(said({ table: owed([["A", 10], ["B", 0], ["C", 0]]) }, { table: owed([["A", 10]]) })).toEqual(["Kundefordringer: 3 rader er blitt 1. Summen er den samme."]);
    expect(said({ table: owed([["A", 10], ["B", 5]]) }, { table: owed([["A", 10]]) })).toEqual(["Kundefordringer: 2 rader er blitt 1."]);
  });

  it("names the lines, whatever order they stand in, and counts the rest", () => {
    const before = owed([["A", 1], ["B", 2], ["C", 3], ["D", 4], ["E", 5]]);
    expect(said({ table: before }, { table: owed([["E", 5], ["D", 4], ["C", 3], ["B", 7], ["A", 1]]) })).toEqual(["Kundefordringer, B: 2 er blitt 7."]);
    const all = said({ table: before }, { table: owed(before.rows.map(([n, v]) => [n, v + 10])) });
    expect(all).toHaveLength(4);
    expect(all[3]).toBe("Kundefordringer: 2 tall til er endret.");
  });

  it("names a month in the chart, and what came and went", () => {
    const points = (v: number): [string, number][] => [["2026-09-01", 5], ["2026-10-01", v]];
    expect(said({ value: 1, points: points(7), grain: "month" }, { value: 1, points: points(8), grain: "month" })).toEqual(["Kundefordringer, oktober 2026: 7 er blitt 8."]);
    expect(numbersMoved("nb", [one({})], [one({ id: "b", title: "Salg" })])).toEqual({ b: ["Salg: er kommet med."], a: ["Kundefordringer: er tatt ut."] });
    expect(said({ value: 1, table: owed([["A", 1]]) }, { value: 1, table: owed([["A", 1]]) })).toEqual([]);
  });
});
