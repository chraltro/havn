import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

const listConfiguredConnectors = vi.fn();
const uploadFile = vi.fn();
const importFile = vi.fn();
const previewFile = vi.fn();
const regenerateConnector = vi.fn();
const previewConnectorScript = vi.fn();
const editConnector = vi.fn();
const resetCDCWatermark = vi.fn();
const getCDCStatus = vi.fn();

vi.mock("../api", () => ({
  api: {
    listAvailableConnectors: () => Promise.resolve([{ name: "postgres", display_name: "PostgreSQL", params: [
      { name: "host", description: "Server" }, { name: "password", description: "Password", secret: true },
    ] }, { name: "snowflake", display_name: "Snowflake", description: "A warehouse", default_schedule: "0 6 * * *", params: [{ name: "account", description: "Account" }] },
    { name: "shopify", display_name: "Shopify", params: [] }]),
    getStarts: () => Promise.resolve({ scheduler_runs: true, starts: [{ kind: "stream", name: "sync-pg", next_run: "2030-01-01T05:00:00Z", timezone: null }] }),
    previewConnectorScript: (...args) => previewConnectorScript(...args),
    editConnector: (...args) => editConnector(...args),
    listConfiguredConnectors: (...args) => listConfiguredConnectors(...args),
    getConnectorHealth: () => Promise.resolve([]),
    uploadFile: (...args) => uploadFile(...args),
    importFile: (...args) => importFile(...args),
    previewFile: (...args) => previewFile(...args),
    regenerateConnector: (...args) => regenerateConnector(...args),
    getCDCStatus: (...args) => getCDCStatus(...args),
    resetCDCWatermark: (...args) => resetCDCWatermark(...args),
  },
}));

let me = null;
vi.mock("../AuthContext", async (original) => ({ ...(await original()), useMe: () => me }));
vi.mock("../shell/SimpleViewLink", async (original) => ({ ...(await original()), useSimpleViewEnabled: (ask) => ask }));

const { default: DataSourcesPanel, syncedLines } = await import("./DataSourcesPanel");

const CONNECTOR = { name: "pg", type: "postgres", has_script: true, script_path: "ingest/connector_pg.py", params: { host: "h", password: "***" }, stream: "sync-pg", schedule: "0 6 * * *" };
const CHANGE = { path: "ingest/connector_pg.py", old_path: null, status: "M", added: 0, removed: 1, patch: "@@ -1,2 +1,1 @@\n db.load()\n-# mine\n", binary: false, cut: false, withheld: false };

beforeEach(() => {
  for (const fn of [listConfiguredConnectors, uploadFile, regenerateConnector, previewConnectorScript, editConnector, resetCDCWatermark, getCDCStatus]) fn.mockReset();
  listConfiguredConnectors.mockResolvedValue([CONNECTOR]);
  getCDCStatus.mockResolvedValue([]);
});

describe("DataSourcesPanel", () => {
  it("goes on from the import page to the databases that are read by a connector", async () => {
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    await screen.findByRole("button", { name: "Manage (1)" });
    fireEvent.click(screen.getByRole("button", { name: "Database Import" }));
    const kinds = screen.getByRole("combobox");
    expect([...kinds.options].map((o) => o.text)).toEqual(["PostgreSQL", "MySQL", "SQLite", "Snowflake"]);
    fireEvent.change(kinds, { target: { value: "snowflake" } });
    expect(screen.getByDisplayValue("snowflake_1")).toBeInTheDocument();
  });

  it("says in words when a connector runs", async () => {
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Recurring Connector" }));
    expect(screen.getByRole("button", { name: "Set up Snowflake" })).toHaveTextContent("Unless you choose otherwise: Every day at 06:00");
  });

  it("takes a file that is dropped on the page", async () => {
    uploadFile.mockResolvedValue({ name: "a.csv", path: "data/a.csv", size: 10 });
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));
    const file = new File(["a"], "a.csv");
    fireEvent.drop(screen.getByRole("button", { name: "Choose file" }).parentElement, { dataTransfer: { files: [file] } });
    await waitFor(() => expect(uploadFile).toHaveBeenCalledWith(file));
  });

  it("shows which lines are lost before it writes the script again", async () => {
    previewConnectorScript.mockResolvedValue({ status: "success", change: CHANGE });
    regenerateConnector.mockResolvedValue({ status: "success", script_path: "ingest/connector_pg.py" });
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Manage (1)" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate" }));

    const lost = await screen.findByRole("group", { name: "Changes in ingest/connector_pg.py" });
    expect(lost).toHaveTextContent("Writes ingest/connector_pg.py again. Your edits are lost.");
    expect(lost).toHaveTextContent("# mine");
    expect(regenerateConnector).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep the script" }));
    expect(screen.queryByRole("group", { name: "Changes in ingest/connector_pg.py" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    fireEvent.click(await screen.findByRole("button", { name: "Write the script again" }));
    await waitFor(() => expect(regenerateConnector).toHaveBeenCalledWith("pg"));
  });

  it("says so when the script would come out the same", async () => {
    previewConnectorScript.mockResolvedValue({ status: "success", change: null });
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Manage (1)" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    expect(await screen.findByText(/already as havn would write it/)).toBeTruthy();
  });

  it("changes a path and the time on the page, and keeps a password that is left empty", async () => {
    editConnector.mockResolvedValueOnce({ status: "edited", change: CHANGE }).mockResolvedValueOnce({ status: "success" });
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Manage (1)" }));
    expect(await screen.findByText(/Next run/)).toHaveTextContent("Every day at 06:00. Next run");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByLabelText(/^Password/)).toHaveValue("");
    expect(screen.getByLabelText(/^Password/)).toHaveAttribute("placeholder", "Leave empty to keep the one you have");
    fireEvent.change(screen.getByLabelText("Host"), { target: { value: "other" } });
    fireEvent.change(screen.getByLabelText("Schedule (cron)"), { target: { value: "0 7 * * *" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(await screen.findByRole("button", { name: "Save and write the script again" }));
    await waitFor(() => expect(screen.queryByLabelText("Host")).toBeNull());
    expect(editConnector.mock.calls).toEqual([
      ["pg", { config: { host: "other" }, schedule: "0 7 * * *", overwrite: false }], ["pg", { config: { host: "other" }, schedule: "0 7 * * *", overwrite: true }],
    ]);
    expect(listConfiguredConnectors).toHaveBeenCalledTimes(2);
  });

  it("proposes a table name SQL takes, and says next to the button why an import failed", async () => {
    uploadFile.mockResolvedValue({ name: "2024 kjøp.csv", path: "/p/data/2024 kjøp.csv", size: 10 });
    importFile.mockResolvedValue({ status: "error", error: "Error when sniffing file" });
    const { container } = render(<DataSourcesPanel addOutput={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a"], "2024 kjøp.csv")] } });
    await waitFor(() => expect(screen.getByPlaceholderText("auto")).toHaveValue("_2024_kjop"));
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Import failed: Error when sniffing file");
    expect(importFile).toHaveBeenCalledWith("/p/data/2024 kjøp.csv", "landing", "_2024_kjop", undefined);
  });

  it("shows an Excel file's sheets, and imports the one that is chosen", async () => {
    uploadFile.mockResolvedValue({ name: "Budget.xlsx", path: "data/Budget.xlsx", size: 10 });
    previewFile.mockImplementation((path, schema, table, sheet) => Promise.resolve({
      columns: ["id"], rows: [[1]], sheets: sheet === "Costs" ? ["Costs", "Income"] : ["Income", "Costs"],
    }));
    importFile.mockReset();
    importFile.mockResolvedValue({ status: "success", rows: 1, table: "landing.budget" });
    const { container } = render(<DataSourcesPanel addOutput={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a"], "Budget.xlsx")] } });
    const pick = await screen.findByLabelText("Sheet");
    expect(pick).toHaveValue("Income");
    fireEvent.change(pick, { target: { value: "Costs" } });
    await waitFor(() => expect(previewFile.mock.calls.at(-1)[3]).toBe("Costs"));
    expect([...pick.options].map((o) => o.value)).toEqual(["Income", "Costs"]);
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(importFile).toHaveBeenCalledWith("data/Budget.xlsx", "landing", "budget", "Costs"));
  });

  it("sends an account without Python to the simple view with a file, and offers nothing it cannot do", async () => {
    me = { username: "hilde", role: "editor", attributes: { no_python: true } };
    render(<DataSourcesPanel addOutput={vi.fn()} />);
    expect(await screen.findByRole("link", { name: "Upload a file in the simple view" })).toHaveAttribute("href", "/simple/sources");
    expect(screen.queryByRole("button", { name: "Upload file" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Recurring Connector" })).toBeNull();
    me = null;
  });

  it("says how much a sync brought", () => {
    const one = { table: "landing.hr_employees", rows: 60, columns: 9, rejected: 0 };
    expect(syncedLines("hr", { tables: [one], duration_ms: 219 })).toEqual(['Synced "hr", landing.hr_employees: 60 rows, 9 columns, 0 rejected (219ms)']);
    expect(syncedLines("hr", { tables: [one, { table: "landing.b", rows: 1, columns: 1 }], duration_ms: 5 })[2]).toBe("  landing.b: 1 row, 1 column");
    expect(syncedLines("hr", { duration_ms: 5 })).toEqual(['Synced "hr" (5ms)']);
  });

  it("says which columns were held back, and leaves it standing", async () => {
    uploadFile.mockResolvedValue({ name: "staff.csv", path: "data/staff.csv", size: 10 });
    importFile.mockResolvedValue({ status: "success", rows: 2, table: "landing.staff", held: [{ table: "staff", column: "annual_salary", why: "looks like somebody's pay" }] });
    const { container } = render(<DataSourcesPanel addOutput={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a"], "staff.csv")] } });
    await waitFor(() => expect(screen.getByPlaceholderText("auto")).toHaveValue("staff"));
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText(/Held back: staff.annual_salary looks like somebody's pay/)).toBeInTheDocument();
  });

  it("asks before an import replaces a table that is there", async () => {
    uploadFile.mockResolvedValue({ name: "Sales.csv", path: "/p/data/Sales.csv", size: 10 });
    importFile.mockReset();
    importFile.mockResolvedValue({ status: "success", rows: 2, table: "landing.sales" });
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
    const { container } = render(
      <DataSourcesPanel addOutput={vi.fn()} showConfirm={showConfirm} tables={[{ schema: "landing", name: "sales" }]} />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a"], "Sales.csv")] } });
    await waitFor(() => expect(screen.getByPlaceholderText("auto")).not.toHaveValue(""));

    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(showConfirm.mock.calls[0][1]).toContain("landing.");
    expect(importFile).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(importFile).toHaveBeenCalledTimes(1));
  });

  it("disables the file input and Import while a file uploads", async () => {
    let finish;
    uploadFile.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(<DataSourcesPanel addOutput={vi.fn()} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Upload file" }));

    const input = document.querySelector('input[type="file"]');
    fireEvent.change(input, { target: { files: [new File(["a,b\n1,2\n"], "data.csv", { type: "text/csv" })] } });

    expect(input.disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toBe("Uploading…");
    expect(screen.getByRole("button", { name: "Uploading…" }).disabled).toBe(true);

    await act(async () => { finish({ name: "data.csv", path: "/uploads/data.csv", size: 8 }); });

    expect(input.disabled).toBe(false);
    expect(screen.getByRole("button", { name: "Import" }).disabled).toBe(false);
    expect(screen.getByText("Uploaded: data.csv")).toBeInTheDocument();
  });

  it("reports a failed watermark reset instead of only logging it", async () => {
    getCDCStatus.mockResolvedValue([{ connector: "pg", table: "orders", cdc_mode: "incremental" }]);
    resetCDCWatermark.mockRejectedValue(new Error("connector is syncing"));
    const addOutput = vi.fn();
    render(<DataSourcesPanel addOutput={addOutput} showConfirm={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Manage (1)" }));

    fireEvent.click(await screen.findByRole("button", { name: "Reset watermark" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => expect(addOutput).toHaveBeenCalledWith("error", expect.stringContaining("connector is syncing")));
  });
});
