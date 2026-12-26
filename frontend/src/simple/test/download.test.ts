import { describe, expect, it } from "vitest";
import { fileName, tableFile } from "../download";
import type { Table } from "../types";

const table: Table = {
  columns: [{ name: "month", label: "Måned" }, { name: "customer" }, { name: "secret", hidden: true }, { name: "amount", label: "Beløp" }],
  rows: [
    ["2026-11-01 00:00:00", "Berg; Sønn AS", null, 1234.5],
    ["2026-10-01 00:00:00", '=HYPERLINK("x")', null, -20],
    ["2026-09-01 08:30:00", "Line\nbreak", null, null],
  ],
  row_count: 3,
  truncated: false,
};

describe("the numbers as a file", () => {
  it("is written the way a Norwegian spreadsheet reads it", () => {
    const lines = tableFile("nb", table).split("\r\n");
    expect(lines[0]).toBe("\uFEFFMåned;Customer;Beløp");
    expect(lines[1]).toBe('2026-11-01;"Berg; Sønn AS";1234,5');
    expect(lines[3]).toBe('2026-09-01 08:30:00;"Line\nbreak";');
  });

  it("uses commas and points in English", () => {
    expect(tableFile("en", table).split("\r\n")[1]).toBe("2026-11-01,Berg; Sønn AS,1234.5");
  });

  it("leaves out a column the reader may not see", () => {
    expect(tableFile("nb", table)).not.toMatch(/secret/i);
  });

  it("does not let a cell run as a formula, and keeps a negative number a number", () => {
    const line = tableFile("nb", table).split("\r\n")[2];
    expect(line).toBe('2026-10-01;"\'=HYPERLINK(""x"")";-20');
  });

  it("names the file in letters every browser keeps", () => {
    expect(fileName("Bruttofortjeneste per måned")).toBe("Bruttofortjeneste per maned.csv");
    expect(fileName('Salg: "øst" / vest?')).toBe("Salg ost vest.csv");
    expect(fileName("  ")).toBe("havn.csv");
  });
});
