import { describe, expect, it } from "vitest";
import { choices } from "./HowMany";
import { counts, fold } from "./fold";
import type { Row } from "./types";

/* tests/test_report_charts.py holds the PDF to the same. */
const cities: Row[] = [["Oslo", 50], ["Moss", 30], ["Bodø", 20], ["Lom", 15], ["Voss", 10]];
const names = (type: string, config: Record<string, unknown>) => fold(type, ["city", "n"], cities, false, config, "en").rows.map((r) => r[0]);

describe("how many names a chart shows", () => {
  it("is all of them until someone chooses, and then the largest", () => {
    expect(names("donut", {})).toHaveLength(5);
    expect(names("bar", { rows: 500 })).toHaveLength(5);
    expect(names("hbar", { rows: 2 })).toEqual(["Oslo", "Moss"]);
  });

  it("keeps the others as one piece of a whole, unless they are to be left out", () => {
    const got = fold("donut", ["city", "n"], cities, false, { rows: 2 }, "nb");
    expect(got.rows[2]).toEqual(["Andre", 45]);
    expect(got.left).toEqual({ names: ["Bodø", "Lom", "Voss"], rows: [[20, 15, 10]], more: 0 });
    expect(names("treemap", { rows: 3, rest: "out" })).toEqual(["Oslo", "Moss", "Bodø"]);
    expect(names("hbar", { rows: 2, rest: "together" })).toEqual(["Oslo", "Moss", "Other"]);
  });

  it("adds the others of a split together at every place", () => {
    const rows: Row[] = [["Jan", 50, 30, 20, null], ["Feb", 10, 60, null, null]];
    const got = fold("stacked", ["month", "a", "b", "c", "d"], rows, true, { rows: 2 }, "en");
    expect(got.columns).toEqual(["month", "a", "b", "Other"]);
    expect(got.rows).toEqual([["Jan", 50, 30, 20], ["Feb", 10, 60, null]]);
    expect(fold("line", ["month", "a", "b", "c", "d"], rows, true, { rows: 2 }, "en").columns).toEqual(["month", "a", "b"]);
  });

  it("stops a pie nobody chose for at twelve", () => {
    const many: Row[] = [...Array(20).keys()].map((i) => [`N${i}`, 100 - i]);
    expect(fold("pie", ["name", "n"], many, false, {}, "en").rows).toHaveLength(13);
    expect(fold("pie", ["name", "n"], many, false, { rows: 500 }, "en").rows).toHaveLength(20);
  });

  it("is not a question for a chart without names", () => {
    expect(counts("line", ["month", "n"], [["2026-01-01", 1], ["2026-02-01", 2]], false)).toBeNull();
    expect(counts("histogram", ["city", "n"], cities, false)).toBeNull();
  });

  it("can be every number there is, and one that was set elsewhere", () => {
    expect(choices(6)).toEqual([1, 2, 3, 4, 5]);
    expect(choices(120, 37)).toEqual([...Array(30).keys()].map((i) => i + 1).concat(37, 40, 50, 75, 100));
  });
});
