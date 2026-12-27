import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

const describeTable = vi.fn();
const runQuery = vi.fn();

vi.mock("./api", () => ({
  api: {
    listMaskingPolicies: () => Promise.resolve([]),
    getStructuredDocs: () => Promise.resolve({ schemas: [] }),
    describeTable: (...a) => describeTable(...a),
    runQuery: (...a) => runQuery(...a),
  },
}));
vi.mock("./HintSystem", () => ({ useHintTriggerFn: () => () => {} }));

const { default: TablesPanel } = await import("./TablesPanel");

const COLUMNS = [{ name: "id", type: "INTEGER" }, { name: "name", type: "VARCHAR" }];
const preview = (rows) => ({ columns: ["id", "name"], column_types: ["INTEGER", "VARCHAR"], rows });

function deferred() {
  let resolve; let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

beforeEach(() => {
  describeTable.mockReset().mockResolvedValue({ columns: COLUMNS });
  runQuery.mockReset().mockImplementation(async (sql) => {
    if (sql.includes("COUNT(*)")) return { columns: ["cnt"], rows: [[2]] };
    return preview([[1, "ada"], [2, "bob"]]);
  });
});

describe("TablesPanel load errors", () => {
  it("keeps the table on screen when a sort fails, and clears the error on the next sort", async () => {
    render(<TablesPanel selectedTable="silver.people" tables={[]} />);
    await screen.findByText("ada");

    runQuery.mockRejectedValueOnce(new Error("sort failed in the server"));
    fireEvent.click(screen.getByTitle("Sort by name"));

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load sorted rows: sort failed in the server");
    expect(screen.getByText("ada")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Query this table|Show stats/ })).toBeInTheDocument();

    fireEvent.click(screen.getByTitle("Sort by id"));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("replaces the table with the error and a Retry when the first load fails", async () => {
    describeTable.mockRejectedValueOnce(new Error("no such table"));
    render(<TablesPanel selectedTable="silver.people" tables={[]} />);

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load silver.people: no such table");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("ada")).toBeInTheDocument();
  });

  it("shows a failed stats query instead of 'no numeric columns'", async () => {
    render(<TablesPanel selectedTable="silver.people" tables={[]} />);
    await screen.findByText("ada");

    runQuery.mockRejectedValueOnce(new Error("stats timed out"));
    fireEvent.click(screen.getByRole("button", { name: "Show stats" }));

    expect((await screen.findByRole("alert")).textContent).toContain("Could not load stats: stats timed out");
    expect(screen.queryByText(/No numeric columns/)).toBeNull();
  });

  it("drops a stats response that arrives after another table was selected", async () => {
    const slow = deferred();
    const { rerender } = render(<TablesPanel selectedTable="silver.people" tables={[]} />);
    await screen.findByText("ada");

    runQuery.mockImplementationOnce(() => slow.promise);
    fireEvent.click(screen.getByRole("button", { name: "Show stats" }));
    rerender(<TablesPanel selectedTable="silver.other" tables={[]} />);
    await waitFor(() => expect(describeTable).toHaveBeenCalledWith("silver", "other"));
    await screen.findByText("ada");

    slow.resolve({ columns: ["id_min", "id_max", "id_nulls"], rows: [[1, 99, 0]] });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Stats for numeric columns")).toBeNull();
    expect(screen.getByRole("button", { name: "Show stats" })).not.toBeDisabled();
  });
});
