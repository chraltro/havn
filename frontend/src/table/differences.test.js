import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { settled, told, withoutText } from "./differences";

// The same cases as tests/test_differences.py reads.
const cases = JSON.parse(readFileSync(resolve(__dirname, "../../../tests/differences.json"), "utf-8"));

describe("the total of a difference", () => {
  it.each(cases.settled)("$name", ({ called, numbers, totals, hows, periods, out, gaps, dropped }) => {
    const got = settled(called, numbers, totals, hows ?? undefined, periods);
    expect(got.totals.map((v) => (v === null ? null : +v.toFixed(9)))).toEqual(out.map((v) => (v === null ? null : +v.toFixed(9))));
    expect([got.gaps, got.dropped]).toEqual([gaps, dropped]);
  });
  it.each(cases.text)("is explained under the table: $en", ({ gaps, nb, en }) => {
    expect(withoutText(gaps, "nb", (c) => c, (_, v) => v)).toBe(nb);
    expect(withoutText(gaps, "en", (c) => c, (_, v) => v)).toBe(en);
  });
  it("names the first rows and counts the others", () => {
    const rows = [0, 1, 2, 3, 4].map((i) => [`m${i}`, 1, null, null]);
    expect(told([{ of: 3, has: 1, lacks: 2, rows: [0, 1, 2, 3, 4], counted: false }], ["month", "budget", "actual", "variance"], rows, [0])).toEqual([
      { of: "variance", has: "budget", lacks: "actual", by: ["month"], names: [["m0"], ["m1"], ["m2"]], count: 5, counted: false },
    ]);
  });
  it("names a month that is left out whole once", () => {
    const rows = [["Nov", "A", 1, 1, 0], ["Nov", "B", 1, 1, 0], ["Dec", "A", 1, null, null], ["Dec", "B", 1, null, null]];
    const said = (at) => told([{ of: 4, has: 2, lacks: 3, rows: at, counted: false }], ["month", "group", "actual", "budget", "variance"], rows, [0, 1]).map((g) => [g.by, g.names, g.count]);
    expect(said([2, 3])).toEqual([[["month"], [["Dec"]], 1]]);
    expect(said([3])).toEqual([[["month", "group"], [["Dec", "B"]], 1]]);
  });
});
