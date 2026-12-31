import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import SortableTable from "../SortableTable";
import { Rows } from "../print/PaperTable";
import { writtenReport } from "../print/reportTable";
import { rowsIn } from "../print/onPaper";
import { together, withSums } from "./subtotals";

afterEach(cleanup);

const columns = ["kind", "account", "amount"];
const rows = [["Pay", "Wages", 30], ["Pay", "Holiday", 5], ["Rent", "Office", 20], ["Rent", "Store", 7]];
const per = { by: "kind", sums: [["Pay", [null, null, 35]], ["Rent", [null, null, 27]]] };
const lines = () => [...document.querySelectorAll("tbody tr")].map((r) => [...r.cells].map((c) => c.textContent).join("|"));

describe("a sum for each name in a table", () => {
  it("stands under the last row of the name, also where only some of the rows are shown", () => {
    expect(withSums(columns, rows, per).map((l) => (l.sum ? `= ${l.sum.of} ${l.sum.values[2]}` : l.row[1]))).toEqual(["Wages", "Holiday", "= Pay 35", "Office", "Store", "= Rent 27"]);
    expect(withSums(columns, rows.slice(0, 1), per).at(-1).sum.values[2]).toBe(35);
    expect(withSums(columns, rows, null)).toBeNull();
    expect(together(columns, [rows[2], rows[0], rows[3], rows[1]], per).map((r) => r[1])).toEqual(["Office", "Store", "Wages", "Holiday"]);
  });

  it("keeps the names together when the table is sorted in the engineer view", () => {
    render(<SortableTable report columns={columns} rows={rows} columnTypes={["VARCHAR", "VARCHAR", "DOUBLE"]} per={per} showSummary />);
    expect(lines()).toEqual(["Pay|Wages|30", "Pay|Holiday|5", "Total Pay||35", "Rent|Office|20", "Rent|Store|7", "Total Rent||27"]);
    fireEvent.click(screen.getByText(/amount/i));
    expect(lines()).toEqual(["Pay|Holiday|5", "Pay|Wages|30", "Total Pay||35", "Rent|Store|7", "Rent|Office|20", "Total Rent||27"]);
  });

  it("is on paper too, and is not counted as a row", () => {
    expect(writtenReport({ columns: ["active", "sum"], labels: ["Active", "Sum"], rows: [[true, 3], [null, null]], columnTypes: ["BOOLEAN", "DOUBLE"] }).rows).toEqual([["Yes", "3"], ["empty", "\u2013"]]);
    // A grade is a name too, where the numbers are of the grades.
    const grades = { columns: ["rating", "sum"], labels: ["Rating", "Sum"], rows: [[1, 3], [null, 4]], columnTypes: ["INTEGER", "DOUBLE"] };
    expect([writtenReport(grades), writtenReport({ ...grades, named: true })].map((t) => t.rows[1][0])).toEqual(["\u2013", "empty"]);
    expect(writtenReport({ columns: ["name", "sum"], labels: ["Name", "Sum"], rows: [[null, 3]], columnTypes: ["VARCHAR", "DOUBLE"], hiddenColumns: { name: true } }).rows).toEqual([["hidden", "3"]]);
    const table = writtenReport({ columns, labels: columns, rows, columnTypes: ["VARCHAR", "VARCHAR", "DOUBLE"], per });
    expect(table.rows[2]).toEqual(["Total Pay", "", "35"]);
    expect(table.styles[2][0]).toEqual({ fontWeight: 600 });
    expect(rowsIn(table)).toBe(4);
    expect(rowsIn(table, 3)).toBe(2);
  });
});

describe("the total of a variance", () => {
  const year = { columns: ["month", "actual", "budget", "variance"], labels: ["Month", "Actual", "Budget", "Variance"], columnTypes: ["VARCHAR", "DOUBLE", "DOUBLE", "DOUBLE"], rows: [["Oct", 100, 90, 10], ["Nov", 200, 180, 20], ["Dec", null, 50, null]] };
  const said = "Dec has budget but no actual, and is not in the total of variance.";

  it("is of the rows that have both, and a line says which ones have not", () => {
    const { rerender } = render(<SortableTable report {...year} showSummary />);
    expect(screen.getByText(said)).toBeInTheDocument();
    rerender(<SortableTable report {...year} />);
    expect(screen.queryByText(said)).toBeNull();
  });

  it("says so on paper too, in the language of the paper", () => {
    const paper = writtenReport({ ...year, showSummary: true });
    expect(paper.total).toEqual(["Total", "300", "320", "30"]);
    expect(paper.note).toBe(said);
    expect(writtenReport({ ...year, showSummary: true, locale: "nb" }).note).toBe("Dec har budget, men ikke actual, og er ikke med i summen av variance.");
    render(<table><Rows table={paper} rows={[0, 3]} total /></table>);
    expect(screen.getByText(said)).toBeInTheDocument();
  });
});
