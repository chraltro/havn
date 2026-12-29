import { describe, expect, it, vi } from "vitest";
import React, { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import SortableTable from "../SortableTable";
import { ColumnFormats } from "../NumberFormat";
import { writtenReport } from "../print/reportTable";
import { displayNames } from "./SavedChart";
import { formatsOf, tableLook } from "./tableLook";

const columns = ["customer", "revenue"];
const rows = [["Aasen", 100], ["Berg", -50], ["Dahl", null]];
const config = { tableHead: "#12355b", tableStripes: true, columnFormats: { revenue: { name: "Sales", align: "left", width: 90, bar: "#257de0" } } };

describe("the look of a table", () => {
  it("is nothing where nobody has chosen, so that such a table is as it was", () => {
    expect(tableLook({ columnFormats: { revenue: { format: "0.0" } } }, columns, rows)).toBeNull();
  });

  it("is the same on the screen and on paper", () => {
    const { container } = render(<SortableTable report columns={columns} labels={displayNames(columns, config)} rows={rows} columnFormats={config.columnFormats} look={config} />);
    const [, head] = container.querySelectorAll("th");
    expect(head.textContent).toContain("Sales");
    expect(head.style.background).toBe("rgb(18, 53, 91)");
    const cells = [...container.querySelectorAll("tbody td")];
    expect(cells[1].style.textAlign).toBe("left");
    const paper = writtenReport({ columns, labels: displayNames(columns, config), rows, columnFormats: config.columnFormats, look: config });
    expect(paper.head).toEqual(["customer", "Sales"]);
    expect(paper.headStyles[1]).toMatchObject({ background: "#12355b", color: "#ffffff" });
    // The bars start at nought, which is a third into the cell when the lowest is minus 50 of 150.
    expect(paper.styles[0][1].backgroundImage).toContain("transparent 33.3%");
    expect(paper.styles[1][1].backgroundImage).toContain("transparent 0.0%");
    expect(paper.styles[2][1].backgroundImage).toBeUndefined();
    expect(paper.styles[1][0].backgroundColor).toBeTruthy();
  });

  it("goes together with how the page writes such numbers, and a format of its own wins", () => {
    const page = { revenue: { displayUnits: "thousands", name: "Old" }, invoices: { format: "0" } };
    expect(formatsOf({ revenue: { name: "Sales" } }, page)).toEqual({ revenue: { displayUnits: "thousands", name: "Sales" }, invoices: { format: "0" } });
    expect(formatsOf({ revenue: { format: "0.0" } }, page).revenue).toEqual({ format: "0.0" });
  });

  it("is chosen for a column, also one that is neither a number nor a date", () => {
    const saved = vi.fn();
    const Panel = () => {
      const [formats, set] = useState();
      return <ColumnFormats st={{}} columns={columns} numeric={["revenue"]} dates={[]} formats={formats} onChange={(f) => (set(f), saved(f))} />;
    };
    render(<Panel />);
    fireEvent.change(screen.getByRole("combobox", { name: "Column to format" }), { target: { value: "customer" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Heading" }), { target: { value: "Client" } });
    expect(saved).toHaveBeenLastCalledWith({ customer: { name: "Client" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Heading" }), { target: { value: "" } });
    expect(saved).toHaveBeenLastCalledWith(undefined);
  });
});
