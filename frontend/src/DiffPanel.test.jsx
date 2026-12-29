import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("./WarehouseContext", () => ({ useWarehouse: () => ({ tables: [] }) }));

const { default: DiffPanel } = await import("./DiffPanel");

describe("DiffPanel", () => {
  it("opens a changed model's diff from the keyboard", async () => {
    const api = {
      runDiff: vi.fn().mockResolvedValue([
        {
          model: "silver.orders", total_before: 3, total_after: 4, added: 1, removed: 0, modified: 0,
          schema_changes: [{ change_type: "added", column: "paid", new_type: "BOOLEAN" }],
        },
      ]),
    };
    render(<DiffPanel api={api} addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Run diff comparison" }));

    const row = await screen.findByRole("button", { name: "Diff details for silver.orders" });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    fireEvent.keyDown(row, { key: " " });

    expect(row.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("Schema Changes")).toBeInTheDocument();
  });

  it("asks for each of its three ways by the name the server knows", async () => {
    const api = { runDiff: vi.fn().mockResolvedValue([]) };
    render(<DiffPanel api={api} addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Full database" }));
    fireEvent.click(screen.getByRole("button", { name: "Run diff comparison" }));
    await vi.waitFor(() => expect(api.runDiff).toHaveBeenCalledWith(null, null, false, "all"));
  });

  it("names a model whose counts are kept back, and shows dashes when its columns changed", async () => {
    const kept = { total_before: null, total_after: null, added: null, removed: null, modified: null, counts_withheld: true };
    const changed = [{ column: "phone", change_type: "added", old_type: "", new_type: "VARCHAR" }];
    const api = {
      runDiff: vi.fn().mockResolvedValue([
        { model: "gold.people", schema_changes: [], ...kept },
        { model: "gold.staff", schema_changes: changed, ...kept },
      ]),
    };
    render(<DiffPanel api={api} addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Run diff comparison" }));
    const row = await screen.findByRole("button", { name: "Diff details for gold.staff" });
    expect(row.textContent).toContain("–––––");
    expect(screen.queryByRole("button", { name: "Diff details for gold.people" })).toBeNull();
    expect(screen.getByText(/Rows not compared for 1 model, because a row policy or mask/).textContent).toContain("gold.people");
  });

  it("names the column that changed, and shows what it held before beside it", async () => {
    const api = { runDiff: vi.fn().mockResolvedValue([
      { model: "gold.pay", total_before: 1174, total_after: 1174, added: 0, removed: 0, modified: 1174, schema_changes: [], primary_key: ["employee_id", "month_start"],
        changed_columns: [{ column: "salary_cost", rows: 1174 }], sample_modified: [{ employee_id: 7, salary_cost: 120, dep: "a" }], sample_before: [{ salary_cost: 100 }] },
      { model: "gold.loose", total_before: 2, total_after: 2, added: 1, removed: 1, modified: 0, schema_changes: [], key_problem: "The key employee_id is not unique" },
    ]) };
    render(<DiffPanel api={api} addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Run diff comparison" }));
    const row = await screen.findByRole("button", { name: "Diff details for gold.pay" });
    expect(row.textContent).toContain("Changed in salary_cost (1,174)");
    expect(screen.getByText("The key employee_id is not unique, so a changed row counts as one removed and one added.")).toBeInTheDocument();
    fireEvent.click(row);
    expect(screen.getByText("found by employee_id, month_start")).toBeInTheDocument();
    const heads = screen.getAllByRole("columnheader").map((h) => h.textContent).join("|");
    expect(heads).toMatch(/employee_id.*salary_cost \(before\).*salary_cost.*dep/);
  });

  it("counts the models below a change, and says what moves them", async () => {
    const row = { total_before: 1, total_after: 1, added: 1, removed: 1, modified: 0, schema_changes: [], because: [] };
    const api = { runDiff: vi.fn().mockResolvedValue([
      { ...row, model: "silver.pay" },
      { ...row, model: "gold.total", because: ["silver.pay"] },
      { ...row, model: "gold.py", added: 0, removed: 0, because: ["silver.pay"], old_inputs: true },
      { ...row, model: "gold.other", added: 0, removed: 0, skipped: true },
    ]) };
    render(<DiffPanel api={api} addOutput={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Run diff comparison" }));
    expect(await screen.findByText("1 model changes, 2 downstream will change.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Diff details for gold.total" }).textContent).toContain("Reads silver.pay, which changes");
    expect(screen.getByRole("button", { name: /1 unchanged model$/ })).toBeInTheDocument();
  });
});
