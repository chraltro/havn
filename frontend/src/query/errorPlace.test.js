import { describe, expect, it } from "vitest";
import { marksOf, placeInBox } from "./errorPlace";
import { linesOf } from "./sqlColours";

const BOX = "SELECT 1;\n\nSELECT id,\n  amont\nFROM bronze.invoice";
const START = BOX.indexOf("SELECT id");
const ERROR = 'Binder Error: Referenced column "amont" not found\n\nLINE 2:   amont\n          ^';

describe("placeInBox", () => {
  it("counts lines from the top of the box, not of the statement", () => {
    const { message, places } = placeInBox(ERROR, { text: BOX, start: START });
    expect(places).toEqual([{ line: 4, col: 3, source: "  amont" }]);
    expect(message).toContain("LINE 4:   amont\n          ^");
  });

  it("keeps the mark under the same character when the number gets longer", () => {
    const text = `${"\n".repeat(98)}SELECT id,\n  amont`;
    const { message, places } = placeInBox(ERROR, { text, start: 98 });
    expect(places[0]).toMatchObject({ line: 100, col: 3 });
    expect(message).toContain("LINE 100:   amont\n            ^");
  });

  it("adds what stands before the statement on its first line", () => {
    const text = "SELECT 1; SELECT amont";
    const { places } = placeInBox("x\n\nLINE 1: SELECT amont\n               ^", { text, start: 10 });
    expect(places[0].col).toBe(18);
  });

  it("finds every line that is named in words", () => {
    const { message, places } = placeInBox("Line 1: there is no iff() here.\nLine 2: there is no nvl() here.", { text: BOX, start: START });
    expect(places.map((p) => p.line)).toEqual([3, 4]);
    expect(message.split("\n")[1]).toBe("Line 4: there is no nvl() here.");
  });

  it("leaves an error without a line alone", () => {
    expect(placeInBox("Table was not dropped", { text: BOX, start: 0 })).toEqual({ message: "Table was not dropped", places: [] });
  });
});

it("takes the mark away when the line is changed", () => {
  const { places } = placeInBox(ERROR, { text: BOX, start: START });
  expect(marksOf(places, BOX, "wrong")).toEqual({ 4: "wrong" });
  expect(marksOf(places, BOX.replace("amont", "amount"), "wrong")).toEqual({});
});

describe("linesOf", () => {
  const all = (sql) => linesOf(sql).map((l) => l.map(([, t]) => t).join("")).join("\n");
  it("keeps every character", () => {
    for (const sql of [BOX, "", "\n\n", "-- a\n/* b\nc */ 'it''s\n", "SELECT 'not closed\nFROM x", "SELECT $$a;b$$, $1, $dag, 1.5e3, å_navn"]) expect(all(sql)).toBe(sql);
  });
  it("tells words, texts, comments and calls apart", () => {
    expect(linesOf("SELECT sum(x.date) -- select\nFROM 'a\nb'")).toEqual([
      [["keyword", "SELECT"], ["", " "], ["call", "sum"], ["", "(x.date) "], ["comment", "-- select"]],
      [["keyword", "FROM"], ["", " "], ["text", "'a"]],
      [["text", "b'"]],
    ]);
  });
});
