import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";

let contents = [];
vi.mock("./api", () => ({
  api: {
    listMaskingPolicies: () => Promise.resolve([]),
    listTableContents: () => Promise.resolve(contents),
    getStructuredDocs: () => Promise.resolve({ schemas: [] }),
  },
}));
vi.mock("./HintSystem", () => ({ useHintTriggerFn: () => () => {} }));

const { default: TablesPanel } = await import("./TablesPanel");

const TABLES = [
  { schema: "_havn", name: "run_log" },
  { schema: "information_schema", name: "columns" },
  { schema: "gold", name: "sales" },
  { schema: "landing", name: "orders" },
];

describe("TablesPanel overview", () => {
  it("shows the project's tables first and keeps havn's own folded away", async () => {
    render(<TablesPanel tables={TABLES} />);
    await act(async () => {});
    expect(screen.getByText("2 tables across 2 schemas")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /^(orders|sales)$/ }).map((b) => b.textContent)).toEqual(["orders", "sales"]);
    expect(screen.queryByText("run_log")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show system tables (2)" }));
    expect(screen.getByText("run_log")).toBeTruthy();
    expect(screen.getByText("columns")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Hide system tables" }));
    expect(screen.queryByText("run_log")).toBeNull();
  });

  it("says how much is in each table, and leaves the sums of a ledger to the sources page", async () => {
    contents = [{ schema: "landing", name: "orders", rows: 1200, columns: 4, first: "2026-01-02", last: "2026-11-30", vouchers: 310, debit: 10, credit: -10, built_at: "2026-12-28 10:00:01" }];
    render(<TablesPanel tables={TABLES} />);
    await act(async () => {});
    contents = [];
    const cells = screen.getByRole("button", { name: "orders" }).closest("tr");
    expect(cells).toHaveTextContent(/1.200/);
    expect(cells).not.toHaveTextContent("310");
    expect(cells).toHaveTextContent("2026-11-30");
  });

  it("has a row for each table before it is known how much is in them, and when it never is", async () => {
    let fail;
    contents = new Promise((_, no) => { fail = no; });
    render(<TablesPanel tables={TABLES} />);
    const row = () => screen.getByRole("button", { name: "orders" }).closest("tr");
    expect(row()).toHaveTextContent(/^orders…+$/);
    expect(screen.getAllByRole("columnheader", { name: "Rows" })).toHaveLength(2);
    await act(async () => fail(new Error("busy")));
    contents = [];
    expect(row()).toHaveTextContent(/^orders$/);
    expect(screen.queryByRole("columnheader", { name: "Rows" })).toBeNull();
  });

  it("has one table for every schema, so the numbers are in the same column", async () => {
    render(<TablesPanel tables={TABLES} />);
    await act(async () => {});
    const table = (name) => screen.getByRole("button", { name }).closest("table");
    expect(table("orders")).toBe(table("sales"));
  });

  it("leads to where models are tidied up, for those who may", async () => {
    const onTidy = vi.fn();
    const { rerender } = render(<TablesPanel tables={TABLES} onTidy={onTidy} />);
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "Tidy up models" }));
    expect(onTidy).toHaveBeenCalled();
    rerender(<TablesPanel tables={TABLES} />);
    expect(screen.queryByRole("button", { name: "Tidy up models" })).toBeNull();
  });

  it("shows system tables when the project has none of its own yet", async () => {
    render(<TablesPanel tables={TABLES.slice(0, 2)} />);
    await act(async () => {});
    expect(screen.getByText("run_log")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /system tables/ })).toBeNull();
  });
});
