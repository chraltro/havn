import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

const runQuery = vi.fn();
vi.mock("./api", () => ({ api: { runQuery: (...a) => runQuery(...a) } }));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardFilterBar, SavedViews } = await import("./DashboardFilterBar");

let ctx;
function renderBar(filters, extra = {}, barProps = {}) {
  ctx = {
    dashboard: { id: "d1", filters, settings: {} },
    globalFilters: {},
    setFilter: vi.fn(),
    parameters: {},
    setParameter: vi.fn(),
    clearCrossFilter: vi.fn(),
    crossFilters: [],
    savedViews: [],
    saveView: vi.fn(),
    loadView: vi.fn(),
    deleteView: vi.fn(),
    ...extra,
  };
  return render(
    <DashboardContext.Provider value={ctx}>
      <DashboardFilterBar />
      <SavedViews {...barProps} />
    </DashboardContext.Provider>,
  );
}

// The options cache is shared across mounts, so each test uses its own SQL.
const dropdown = (sql) => [{ id: "f1", label: "Region", type: "dropdown", column: "region", options_sql: sql }];

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("DashboardFilterBar", () => {
  it("says what was pressed in words", () => {
    const pressed = (column, value) => ({ crossFilters: [{ sourceWidgetId: "w", column, value }] });
    renderBar([], pressed("month", "2026-03-01"));
    expect(screen.getByText("Month: March 2026")).toBeInTheDocument();
    renderBar([{ id: "f", label: "Kunde", type: "text", column: "customer_name" }], pressed("customer_name", "Fjord"));
    expect(screen.getByText("Kunde: Fjord")).toBeInTheDocument();
  });

  it("has yes, no and empty as choices in words", async () => {
    runQuery.mockResolvedValueOnce({ rows: [[true], [false], [""], [null]] });
    const setFilter = vi.fn();
    renderBar(dropdown("SELECT DISTINCT active FROM t"), { setFilter });
    await waitFor(() => expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["All", "Yes", "No", "empty"]));
    fireEvent.change(screen.getByRole("combobox", { name: "Region" }), { target: { value: "\u2205" } });
    expect(setFilter).toHaveBeenLastCalledWith("region", "\u2205");
  });

  it("lets go of one pressed mark and keeps the others", () => {
    renderBar([], { crossFilters: [{ sourceWidgetId: "a", column: "month", value: "2026-03-01" }, { sourceWidgetId: "b", column: "customer", value: "Fjord" }] });
    expect(screen.getByText("Month: March 2026")).toBeInTheDocument();
    fireEvent.click(within(screen.getByText("Customer: Fjord").parentElement).getByRole("button"));
    expect(ctx.clearCrossFilter).toHaveBeenCalledWith("b", "customer");
  });

  it("asks before deleting a saved view", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderBar([], { savedViews: [{ id: "v1", name: "Q3" }] });
    fireEvent.click(screen.getByRole("button", { name: /Views/ }));

    fireEvent.click(screen.getByRole("button", { name: "Delete view Q3" }));
    expect(confirm).toHaveBeenCalledWith('Delete the saved view "Q3"?');
    expect(ctx.deleteView).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Delete view Q3" }));
    expect(ctx.deleteView).toHaveBeenCalledWith("v1");
  });

  it("says when filter options failed to load, and retries", async () => {
    runQuery
      .mockRejectedValueOnce(new Error("Error (400): table not found"))
      .mockResolvedValueOnce({ columns: ["region"], rows: [["north"]] });
    renderBar(dropdown("SELECT DISTINCT region FROM a ORDER BY 1"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Options didn't load");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("option", { name: "north" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reuses cached options for a minute, then loads them again", async () => {
    const sql = "SELECT DISTINCT region FROM b ORDER BY 1";
    runQuery.mockResolvedValue({ columns: ["region"], rows: [["north"]] });
    const first = renderBar(dropdown(sql));
    await screen.findByRole("option", { name: "north" });
    first.unmount();

    const second = renderBar(dropdown(sql));
    await screen.findByRole("option", { name: "north" });
    expect(runQuery).toHaveBeenCalledTimes(1);
    second.unmount();

    const later = Date.now() + 61 * 1000;
    vi.spyOn(Date, "now").mockReturnValue(later);
    runQuery.mockResolvedValue({ columns: ["region"], rows: [["north"], ["south"]] });
    renderBar(dropdown(sql));
    expect(await screen.findByRole("option", { name: "south" })).toBeInTheDocument();
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(2));
  });

  it("names the date range inputs", () => {
    renderBar([{ id: "f2", label: "Order date", type: "date_range", column: "order_date" }]);
    expect(screen.getByLabelText("Order date from")).toHaveAttribute("type", "date");
    expect(screen.getByLabelText("Order date to")).toHaveAttribute("type", "date");
  });

  it("asks with the app's confirm dialog when it has one", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    renderBar([], { savedViews: [{ id: "v1", name: "Q3" }] }, { showConfirm });
    fireEvent.click(screen.getByRole("button", { name: /Views/ }));

    fireEvent.click(screen.getByRole("button", { name: "Delete view Q3" }));
    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(showConfirm).toHaveBeenCalledWith("Delete view", 'Delete the saved view "Q3"?', "Delete", true);
    expect(ctx.deleteView).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Delete view Q3" }));
    await waitFor(() => expect(ctx.deleteView).toHaveBeenCalledWith("v1"));
    expect(confirm).not.toHaveBeenCalled();
  });
});
