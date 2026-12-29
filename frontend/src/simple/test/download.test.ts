import { describe, expect, it } from "vitest";
import { covers, fileName, fileNameOf, tableFile } from "../download";
import type { Headline } from "../types";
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
    expect(lines[1]).toBe('november 2026;"Berg; Sønn AS";1234,5');
    expect(lines[3]).toBe('2026-09-01 08:30:00;"Line\nbreak";');
  });

  it("uses commas and points in English", () => {
    expect(tableFile("en", table).split("\r\n")[1]).toBe("November 2026,Berg; Sønn AS,1234.5");
  });

  it("leaves out a column the reader may not see", () => {
    expect(tableFile("nb", table)).not.toMatch(/secret/i);
  });

  it("does not let a cell run as a formula, and keeps a negative number a number", () => {
    const line = tableFile("nb", table).split("\r\n")[2];
    expect(line).toBe('oktober 2026;"\'=HYPERLINK(""x"")";-20,0');
  });

  it("says in the file's name what the numbers are, for when and whose, each once", () => {
    const head = { grain: "month", period: "2026-11-01" } as Headline;
    const months = { ...table, columns: [{ name: "month", type: "DATE" }], rows: [["2026-11-01"], ["2025-01-01"], [null]] };
    expect(fileNameOf("Resultat per måned", covers("nb", months, head), "Nordlys AS")).toBe("Resultat per måned, januar 2025 til november 2026, Nordlys AS.csv");
    expect(covers("nb", { ...months, columns: [{ name: "customer", type: "VARCHAR" }] }, head)).toBe("november 2026");
    expect(covers("en", table, { grain: null, period: null, as_of: "2026-11-30" } as Headline)).toBe("as of 30 Nov 2026");
    expect(fileNameOf("Resultat november 2026", "november 2026", null)).toBe("Resultat november 2026.csv");
  });

  it("names the file with its own letters", () => {
    expect(fileName("Bruttofortjeneste per måned")).toBe("Bruttofortjeneste per måned.csv");
    expect(fileName('Salg: "øst" / vest?')).toBe("Salg øst vest.csv");
    expect(fileName("  ")).toBe("havn.csv");
  });
});
