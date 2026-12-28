import { describe, expect, it } from "vitest";
import { csvText, fileName, tableName } from "./csv";
import { compareValues } from "./table/cells";

describe("a table as a CSV file", () => {
  it("quotes what needs it, column names too, and marks the letters as UTF-8", () => {
    expect(csvText(["beløp, NOK", 'a"b'], [["æøå", null], ["1\r\n2", -3.5], ["=1+1", "9007199254740993"]]))
      .toBe('\uFEFF"beløp, NOK","a""b"\r\næøå,\r\n"1\r\n2",-3.5\r\n=1+1,9007199254740993\r\n');
  });

  it("has a name every browser keeps", () => {
    expect(fileName("Salg / øst")).toBe("Salg ost.csv");
    expect(fileName("Salg", "json")).toBe("Salg.json");
  });
});

it("sorts numbers that differ only beyond what a number holds", () => {
  const ids = ["9007199254740995", "9007199254740993", 12, null];
  expect([...ids].sort(compareValues)).toEqual([12, "9007199254740993", "9007199254740995", null]);
});

it("makes a table name SQL takes as it stands", () => {
  expect(["2024-sales.csv", "Kjøp og salg (1).csv", "orders.2024.parquet", "å.csv", "売上.csv"].map(tableName))
    .toEqual(["_2024_sales", "kjop_og_salg_1", "orders_2024", "a", "_file"]);
});
