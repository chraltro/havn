import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import DataTable from "../parts/DataTable";
import { nameBeside } from "../rowsOf";
import type { Table } from "../types";
import { show } from "./helpers";

const rows = Array.from({ length: 14 }, (_, i): any[] => [`Kunde ${i + 1}`, (i * 7) % 14, "10.50"]);
rows[3][1] = null;
const table: Table = {
  columns: [
    { name: "customer", type: "VARCHAR", label: "Kunde" },
    { name: "amount", type: "DOUBLE", label: "Beløp", adds: true },
    { name: "share", type: "DECIMAL(18,2)", label: "Andel" },
  ],
  rows,
  row_count: 14,
  truncated: false,
};
const firsts = () => within(screen.getAllByRole("rowgroup")[1]).getAllByRole("row").map((r) => within(r).getAllByRole("cell")[0].textContent);
const sum = () => within(screen.getAllByRole("rowgroup")[2]).getAllByRole("cell").map((c) => c.textContent);

describe("a table", () => {
  it("leaves a cell with nothing in it empty, and says it where a name is missing", () => {
    show(<DataTable table={{ ...table, rows: [[null, null, "1.00"], ["Kunde 2", null, null]], row_count: 2 }} label="Salg" />);
    const said = (row: number) => within(screen.getAllByRole("row")[row]).getAllByRole("cell").map((c) => c.querySelector("span")?.className);
    expect(said(1).slice(0, 2)).toEqual(["sv-none", "sv-sr"]);
    expect(said(2).slice(1)).toEqual(["sv-sr", "sv-sr"]);
  });

  it("keeps its headings in sight when it is long", () => {
    const many = { ...table, rows: Array.from({ length: 40 }, (_, i) => [`Kunde ${i}`, i, "1.00"]), row_count: 40 };
    const { container, rerender } = show(<DataTable table={many} label="Rader" inFull />);
    expect(container.querySelector("[data-tall]")).not.toBeNull();
    rerender(<DataTable table={table} label="Salg" />);
    expect(container.querySelector("[data-tall]")).toBeNull();
  });

  it("adds up on the way down where the lines do, as long as all of them are there in their own order", async () => {
    const lines = [["Salg", 100, "1.00"], ["Varer", -40, "1.00"], ["Lønn", -80, "1.00"], ["Renter", -5, "1.00"]];
    const stops = [{ after: 2, name: "Bruttofortjeneste" }, { after: 3, name: "Driftsresultat" }, { after: 4, name: "Resultat" }];
    show(<DataTable table={{ ...table, rows: lines, row_count: 4, stops }} label="Resultat" />);
    expect(firsts()).toEqual(["Salg", "Varer", "Bruttofortjeneste", "Lønn", "Driftsresultat", "Renter"]);
    const amounts = within(screen.getAllByRole("rowgroup")[1]).getAllByRole("row").map((r) => within(r).getAllByRole("cell")[1]);
    expect(amounts[2]).toHaveTextContent("60");
    // Costs are always minus here, so only a sum that is a loss is in red.
    expect(amounts[1].className).not.toContain("sv-minus");
    expect(amounts[4].className).toContain("sv-minus");
    expect(sum()[0]).toBe("Resultat");
  });

  it("says which rows the total of a variance is not of, and leaves it out where it follows from nothing", async () => {
    const month = { name: "month", type: "VARCHAR", label: "Måned" };
    const amount = (name: string, label: string) => ({ name, type: "DOUBLE", label, adds: true });
    const all = [["Oktober", 100, 90, 10], ["November", 200, 180, 20], ["Desember", null, 50, null]];
    const said = "Desember har budsjett, men ikke faktisk, og er ikke med i summen av avvik.";
    const whole = { columns: [month, amount("actual", "Faktisk"), amount("budget", "Budsjett"), amount("variance", "Avvik")], rows: all, row_count: 3, truncated: false };
    const { unmount } = show(<DataTable table={whole} label="Budsjett" />);
    expect(sum()).toEqual(["Samlet, 3 rader", "300", "320", "30"]);
    expect(screen.getByText(said)).toBeVisible();
    unmount();
    show(<DataTable table={{ ...whole, columns: whole.columns.filter((_, i) => i !== 1), rows: all.map((r) => r.filter((_, i) => i !== 1)) }} label="Budsjett" />);
    expect(sum()).toEqual(["Samlet, 3 rader", "320", ""]);
    expect(screen.queryByText(said)).toBeNull();
  });

  it("is put in order from its headings, the empty last, and back again", async () => {
    show(<DataTable table={table} label="Salg" />);
    const heading = () => screen.getByRole("columnheader", { name: /Beløp/ });
    await userEvent.click(within(heading()).getByRole("button"));
    expect(heading()).toHaveAttribute("aria-sort", "descending");
    expect(firsts()[0]).toBe("Kunde 2");
    expect(firsts().slice(-1)[0]).toBe("Kunde 4");
    await userEvent.click(within(heading()).getByRole("button"));
    expect(heading()).toHaveAttribute("aria-sort", "ascending");
    expect(firsts().slice(-1)[0]).toBe("Kunde 4");
    await userEvent.click(within(heading()).getByRole("button"));
    expect(heading()).not.toHaveAttribute("aria-sort");
    expect(firsts()[1]).toBe("Kunde 2");
    // Names in the order a person would count them.
    await userEvent.click(within(screen.getByRole("columnheader", { name: "Kunde" })).getByRole("button"));
    expect(firsts().slice(0, 3)).toEqual(["Kunde 1", "Kunde 2", "Kunde 3"]);
  });

  it("finds rows, and adds up those that are left and only what can be added up", async () => {
    // With few rows there is nothing to look for.
    const { unmount } = show(<DataTable table={table} label="Salg" />);
    expect(screen.queryByRole("searchbox")).toBeNull();
    unmount();
    const more = Array.from({ length: 16 }, (_, i): any[] => [`Vare ${i + 1}`, 1, "10.50"]);
    show(<DataTable table={{ ...table, rows: [...rows, ...more], row_count: 30 }} label="Salg" asked={{ top: 3, bottom: null }} />);
    expect(sum()[0]).toBe("Samlet, 30 rader");
    await userEvent.type(screen.getByRole("searchbox", { name: "Finn i tabellen" }), "kunde 1");
    expect(firsts()).toEqual(["Kunde 1", "Kunde 10", "Kunde 11", "Kunde 12", "Kunde 13", "Kunde 14"]);
    expect(sum()).toEqual(["Sum", "21", ""]);
    await userEvent.type(screen.getByRole("searchbox"), "xyz");
    expect(screen.getByText("Ingen rader har det.")).toBeInTheDocument();
  });

  it("loads the rest before it is put in order, and adds nothing up before all of it is there", async () => {
    const part = { ...table, rows: rows.slice(0, 5), truncated: true };
    const all = vi.fn(async () => {});
    const { rerender } = show(<DataTable table={part} label="Salg" onAll={all} onMore={async () => {}} />);
    expect(screen.getAllByRole("rowgroup")).toHaveLength(2);
    await userEvent.click(within(screen.getByRole("columnheader", { name: "Beløp" })).getByRole("button"));
    await waitFor(() => expect(all).toHaveBeenCalledTimes(1));
    rerender(<DataTable table={table} label="Salg" onAll={all} onMore={undefined} />);
    expect(firsts()[0]).toBe("Kunde 2");
    expect(sum()[0]).toBe("Samlet, 14 rader");
  });

  it("stands still on paper, and a short one has nothing to look for", () => {
    const { rerender } = show(<DataTable still table={table} label="Salg" />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(sum()).toHaveLength(3);
    rerender(<DataTable table={{ ...table, rows: rows.slice(0, 5), row_count: 5 }} label="Salg" />);
    expect(screen.queryByRole("searchbox")).toBeNull();
  });

  it("has a sum for each group when somebody asks for it", async () => {
    const accounts = {
      columns: [
        { name: "account", type: "VARCHAR", label: "Konto" },
        { name: "kind", type: "VARCHAR", label: "Gruppe" },
        { name: "cost", type: "INTEGER", label: "Kostnad", adds: true },
        { name: "share", type: "DOUBLE", label: "Andel" },
      ],
      rows: [["5000", "Personal", 300, 30], ["6300", "Lokaler", 100, 10], ["5400", "Personal", 40, 4], ["6340", "Lokaler", 20, 2]],
      row_count: 4,
      truncated: false,
    };
    const { container } = show(<DataTable table={accounts} label="Kostnader" />);
    const lines = () => [...container.querySelectorAll("tbody tr")].map((r) => [...r.children].map((c) => c.textContent).join("|"));
    expect(lines()).toHaveLength(4);
    // The account is another in every row, and is no group.
    expect(within(screen.getByRole("combobox", { name: "Summer i tabellen" })).getAllByRole("option").map((o) => o.textContent)).toEqual(["Sum av alt", "Sum per gruppe"]);
    await userEvent.selectOptions(screen.getByRole("combobox"), "Sum per gruppe");
    expect(lines()).toEqual(["5000|Personal|300|30", "5400|Personal|40|4", "Sum Personal||340|", "6300|Lokaler|100|10", "6340|Lokaler|20|2", "Sum Lokaler||120|"]);
    expect(sum()).toEqual(["Samlet, 4 rader", "", "460", ""]);
  });

  it("has them from the start where the question asked for them, and one sum when somebody takes them away", async () => {
    const accounts = {
      columns: [{ name: "account", type: "VARCHAR", label: "Konto" }, { name: "name", type: "VARCHAR", label: "Navn" }, { name: "kind", type: "VARCHAR", label: "Gruppe" }, { name: "cost", type: "INTEGER", label: "Kostnad", adds: true }],
      rows: [["5000", "Lønn", "Personal", 300], ["6300", "Husleie", "Lokaler", 100], ["5400", "Avgift", "Personal", 40], ["6340", "Strøm", "Lokaler", 20]],
      row_count: 4,
      truncated: false,
      by: "kind",
    };
    const { container } = show(<DataTable table={accounts} label="Kostnader" />);
    expect(container.querySelectorAll(".sv-subtotal")).toHaveLength(2);
    await userEvent.selectOptions(screen.getByRole("combobox"), "Sum av alt");
    expect(container.querySelectorAll(".sv-subtotal")).toHaveLength(0);
    // The number of an account is said with its name.
    expect(nameBeside("nb", accounts, accounts.rows[1], 0)).toBe("Husleie");
    expect(nameBeside("nb", accounts, accounts.rows[1], 2)).toBe("");
  });

  it("shows the first ones of a report and has all of them on paper, with one sum", async () => {
    const { container } = show(<DataTable still table={{ ...table, ends: [3, 0] }} label="Salg" />);
    expect(container.querySelectorAll("tbody tr:not(.sv-printonly)")).toHaveLength(3);
    expect(container.querySelectorAll("tbody tr.sv-printonly")).toHaveLength(11);
    expect(sum()[0]).toBe("Samlet, 14 rader");
    await userEvent.click(screen.getByRole("button", { name: "Vis alle 14" }));
    expect(container.querySelectorAll("tbody tr.sv-printonly")).toHaveLength(0);
  });
});
