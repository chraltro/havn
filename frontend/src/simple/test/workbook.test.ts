import { describe, expect, it } from "vitest";
import type { Table } from "../types";
import { workbook } from "../workbook";

const table: Table = {
  columns: [
    { name: "month", type: "DATE" },
    { name: "customer", type: "VARCHAR", label: "Kunde" },
    { name: "secret", type: "VARCHAR", hidden: true },
    { name: "revenue", type: "DECIMAL(18,2)", label: "Omsetning (kr)", adds: true },
    { name: "margin", type: "DOUBLE", label: "Margin (%)" },
  ],
  rows: [
    ["2026-10-01", "=Aasen & Sønn", "x", "-68698.16", 34.5],
    ["2026-10-01", null, "y", 100, null],
  ],
  row_count: 2,
  truncated: false,
};

/** The files of a zip whose files are not packed. */
function opened(data: Uint8Array): Record<string, string> {
  const view = new DataView(data.buffer);
  const out: Record<string, string> = {};
  for (let at = 0; view.getUint32(at, true) === 0x04034b50; ) {
    const [size, name] = [view.getUint32(at + 18, true), view.getUint16(at + 26, true)];
    const text = new TextDecoder();
    out[text.decode(data.slice(at + 30, at + 30 + name))] = text.decode(data.slice(at + 30 + name, at + 30 + name + size));
    at += 30 + name + size;
  }
  return out;
}

describe("a table as an Excel file", () => {
  const sheet = (t = table) => opened(workbook("nb", t, ["Omsetning per kunde", "Kontrollert mot regnskapet."]))["xl/worksheets/sheet1.xml"];

  it("adds up the lines and not the sums between them", () => {
    const lines: Table = {
      columns: [{ name: "line", type: "VARCHAR", label: "Linje" }, { name: "result", type: "DOUBLE", label: "Resultat", adds: true }],
      rows: [["Salg", 100], ["Annet", 10], ["Varer", -40], ["Lønn", -30]],
      row_count: 4,
      truncated: false,
      stops: [{ after: 2, name: "Sum inntekter" }, { after: 3, name: "Brutto" }, { after: 4, name: "Resultat i alt" }],
    };
    const xml = sheet(lines);
    const formulas = [...xml.matchAll(/<f>SUM\(([^)]*)\)<\/f><v>([^<]*)</g)].map((m) => [m[1].split(",").length, m[2]]);
    expect(formulas).toEqual([[1, "110"], [2, "70"], [3, "40"]]);
    expect(xml).toContain(">Resultat i alt<");
    expect(xml).not.toContain("autoFilter");
  });

  it("says what it is, and has numbers as numbers and dates as dates", () => {
    const xml = sheet();
    expect(new DOMParser().parseFromString(xml, "application/xml").querySelector("parsererror")).toBeNull();
    expect(xml).toContain(">Omsetning per kunde<");
    // October 2026, shown with its name.
    expect(xml).toContain('<c r="A5" s="3"><v>46296</v></c>');
    expect(xml).toContain('<c r="C5" s="5"><v>-68698.16</v></c>');
    expect(xml).toContain("=Aasen &amp; Sønn");
    expect(xml).not.toContain("secret");
  });

  it("adds up by a formula what can be added up, and not where rows are missing", () => {
    expect(sheet()).toContain('<c r="C7" s="7"><f>SUM(C5:C6)</f><v>-68598.16</v></c>');
    expect(sheet()).not.toContain("SUM(D");
    expect(sheet({ ...table, truncated: true })).not.toContain("<f>");
  });
});
