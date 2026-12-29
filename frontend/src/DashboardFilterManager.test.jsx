import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, within } from "@testing-library/react";

vi.mock("./api", () => ({ api: { getAutocomplete: vi.fn(() => Promise.resolve({ columns: [] })), getStandingStill: vi.fn(() => Promise.resolve({ reads: [] })) } }));
const { api } = await import("./api");

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardFilterManager } = await import("./DashboardFilterManager");

const FILTERS = [{ id: "f1", label: "Region", type: "text", column: "region" }];

async function renderManager(saveDashboard, onClose, filters = FILTERS) {
  render(
    <DashboardContext.Provider value={{ dashboard: { id: "d1", filters }, saveDashboard }}>
      <DashboardFilterManager onClose={onClose} />
    </DashboardContext.Provider>,
  );
  await act(async () => {}); // the column picker's lookup
}

describe("DashboardFilterManager", () => {
  it("stays open with the edits when the save fails", async () => {
    const saveDashboard = vi.fn(() => Promise.resolve(false));
    const onClose = vi.fn();
    await renderManager(saveDashboard, onClose);
    fireEvent.change(screen.getByDisplayValue("Region"), { target: { value: "Sales region" } });

    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save filters" })); });

    expect(screen.getByRole("alert")).toHaveTextContent("Filters not saved");
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByDisplayValue("Sales region")).toBeInTheDocument();
  });

  it("closes once the filters are saved", async () => {
    const saveDashboard = vi.fn(() => Promise.resolve(true));
    const onClose = vi.fn();
    await renderManager(saveDashboard, onClose);

    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save filters" })); });

    expect(saveDashboard).toHaveBeenCalledWith({ filters: FILTERS });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("asks before it closes only when something is changed", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const onClose = vi.fn();
    await renderManager(vi.fn(), onClose);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Cancel" })); });
    expect(confirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByDisplayValue("Region"), { target: { value: "Sales region" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Close" })); });
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
    confirm.mockRestore();
  });

  const column = (schema, table, name, type = "VARCHAR") => ({ schema, table, name, type, full_name: `${schema}.${table}.${name}` });
  const COLUMNS = [
    column("_havn", "ai_calls", "customer_name"), column("information_schema", "tables", "table_name"),
    column("bronze", "customer", "customer_name"), column("gold", "revenue", "customer_name"), column("gold", "costs", "cost_type"),
  ];
  const pickColumn = (search) => {
    fireEvent.click(screen.getByRole("button", { name: /^Column:/ }));
    fireEvent.change(screen.getByRole("combobox", { name: "Search for a column" }), { target: { value: search } });
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search for a column" }), { key: "Enter" });
  };

  it("takes the column that was picked, and its values", async () => {
    api.getAutocomplete.mockResolvedValue({ columns: COLUMNS });
    api.getStandingStill.mockResolvedValue({ reads: ["gold.revenue"] });
    const saveDashboard = vi.fn(() => Promise.resolve(true));
    await renderManager(saveDashboard, vi.fn(), []);
    fireEvent.click(screen.getByRole("button", { name: "+ Add filter" }));

    // The tables of the dashboard come first, and havn's own are not there.
    fireEvent.click(screen.getByRole("button", { name: /^Column:/ }));
    expect(within(screen.getByRole("listbox", { name: "Column" })).getAllByRole("option").map((o) => o.textContent)).toEqual(["customer_namevarchar", "customer_namevarchar", "cost_typevarchar"]);
    expect(screen.getByText("In this dashboard").nextSibling).toHaveTextContent("gold.revenue");
    fireEvent.click(within(screen.getByRole("listbox", { name: "Column" })).getAllByRole("option")[0]);
    expect(screen.getByRole("button", { name: /^Column:/ })).toHaveTextContent("customer_namegold.revenue");
    expect(screen.getByLabelText("Values to choose from, as SQL")).toHaveValue("SELECT DISTINCT customer_name FROM gold.revenue ORDER BY 1");

    pickColumn("gold cost");
    expect(screen.getByLabelText("Values to choose from, as SQL")).toHaveValue("SELECT DISTINCT cost_type FROM gold.costs ORDER BY 1");
    expect(screen.getByDisplayValue("Cost type")).toBeInTheDocument();

    // What somebody wrote is kept, with a way back.
    fireEvent.change(screen.getByLabelText("Values to choose from, as SQL"), { target: { value: "SELECT 'Rent'" } });
    pickColumn("bronze");
    expect(screen.getByLabelText("Values to choose from, as SQL")).toHaveValue("SELECT 'Rent'");
    fireEvent.click(screen.getByRole("button", { name: "Use the values in bronze.customer.customer_name" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save filters" })); });
    expect(saveDashboard.mock.calls[0][0].filters).toMatchObject([
      { label: "Customer name", column: "customer_name", table: "bronze.customer", options_sql: "SELECT DISTINCT customer_name FROM bronze.customer ORDER BY 1" },
    ]);
  });

  it("says what a filter lacks and does not drop it", async () => {
    const saveDashboard = vi.fn(() => Promise.resolve(true));
    await renderManager(saveDashboard, vi.fn(), [{ id: "f", label: "City", type: "text", column: "" }]);
    fireEvent.click(screen.getByRole("button", { name: "Save filters" }));
    expect(screen.getByRole("alert")).toHaveTextContent('Choose a column for the filter "City".');
    expect(saveDashboard).not.toHaveBeenCalled();
  });
});
