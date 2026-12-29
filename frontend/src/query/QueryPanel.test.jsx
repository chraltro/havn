import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";

const runQuery = vi.fn();
const explainQuery = vi.fn();
const formatSql = vi.fn();
const exportCsv = vi.fn();
const profileQuery = vi.fn();
const getEverybodysQueries = vi.fn();
const listTables = vi.fn();
const describeTable = vi.fn();
const getQueryHistory = vi.fn();
const keepQueries = vi.fn();
const clearQueryHistory = vi.fn();
const saveQuery = vi.fn();
const deleteSavedQuery = vi.fn();
const aboutDropping = vi.fn();
const dropTable = vi.fn();

vi.mock("../api", () => ({
  api: {
    runQuery: (...a) => runQuery(...a),
    explainQuery: (...a) => explainQuery(...a),
    profileQuery: (...a) => profileQuery(...a),
    getEverybodysQueries: (...a) => getEverybodysQueries(...a),
    formatSql: (...a) => formatSql(...a),
    exportCsv: (...a) => exportCsv(...a),
    listTables: (...a) => listTables(...a),
    getQueryHistory: (...a) => getQueryHistory(...a),
    keepQueries: (...a) => keepQueries(...a),
    clearQueryHistory: (...a) => clearQueryHistory(...a),
    saveQuery: (...a) => saveQuery(...a),
    deleteSavedQuery: (...a) => deleteSavedQuery(...a),
    aboutDropping: (...a) => aboutDropping(...a),
    dropTable: (...a) => dropTable(...a),
    listMaskingPolicies: () => Promise.resolve([]),
    describeTable: (...a) => describeTable(...a),
  },
}));

// Both measure the DOM; the panel's own behaviour is what is under test.
vi.mock("../ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));
vi.mock("../ExplainPanel", () => ({ default: ({ isAnalyze, onMeasure }) => <div data-testid="plan"><button onClick={onMeasure}>{isAnalyze ? "measured" : "measure"}</button></div> }));

// The panel keeps a module-level session (it outlives tab switches), so each
// test imports a fresh copy of the module.
async function freshPanel() {
  vi.resetModules();
  return (await import("./QueryPanel")).default;
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const result = (rows, extra = {}) => ({
  columns: ["v"],
  column_types: ["VARCHAR"],
  rows: rows.map((r) => [r]),
  row_count: rows.length,
  truncated: false,
  ...extra,
});

// Render and let the mount-time fetches (tables, masking policies) settle.
async function mount(QueryPanel, props = {}) {
  let view;
  await act(async () => { view = render(<QueryPanel addOutput={vi.fn()} {...props} />); });
  return view;
}

function editor() {
  return screen.getByRole("textbox", { name: "SQL query editor" });
}

function type(text) {
  fireEvent.input(editor(), { target: { value: text } });
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  listTables.mockReset().mockResolvedValue([]);
  // A server that keeps what it is given, as the real one does.
  const store = { history: [], saved: [], days: 14 };
  getQueryHistory.mockReset().mockImplementation(() => Promise.resolve({ ...store }));
  keepQueries.mockReset().mockImplementation((qs) => { store.history = [...qs, ...store.history]; return Promise.resolve({ ...store }); });
  clearQueryHistory.mockReset().mockResolvedValue({});
  describeTable.mockReset().mockResolvedValue({ columns: [] });
  formatSql.mockImplementation((sql) => Promise.resolve({ formatted: sql }));
});

describe("QueryPanel sidebar load errors", () => {
  it("says the table list could not be loaded instead of 'No tables in warehouse'", async () => {
    listTables.mockRejectedValueOnce(new Error("catalog locked"));
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);

    expect(screen.getByRole("alert").textContent).toContain("Could not load tables: catalog locked");
    expect(screen.queryByText("No tables in warehouse")).toBeNull();

    listTables.mockResolvedValue([{ schema: "silver", name: "orders" }]);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Retry" })); });
    expect(await screen.findByText("orders")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says the columns could not be loaded when expanding a table fails", async () => {
    listTables.mockResolvedValue([{ schema: "silver", name: "orders" }]);
    describeTable.mockRejectedValueOnce(new Error("describe failed"));
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);

    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show columns of silver.orders" })); });
    expect(screen.getByRole("alert").textContent).toContain("Could not load columns: describe failed");

    describeTable.mockResolvedValue({ columns: [{ name: "order_id", type: "INTEGER" }] });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Retry" })); });
    expect(await screen.findByText("order_id")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("QueryPanel results", () => {  it("replaces the previous rows with the error when a query fails", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockResolvedValueOnce(result(["old-row-value"]));
    type("SELECT 'old-row-value' AS v");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    expect(await screen.findByText("old-row-value")).toBeInTheDocument();

    runQuery.mockRejectedValueOnce(new Error("Binder Error: column x not found"));
    type("SELECT x");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("column x not found");
    expect(screen.queryByText("old-row-value")).not.toBeInTheDocument();
  });

  it("goes to the line of the box an error is about", async () => {
    const QueryPanel = await freshPanel();
    const { container } = await mount(QueryPanel);
    runQuery.mockRejectedValueOnce(new Error('Binder Error: no "amont"\n\nLINE 2:   amont\n          ^'));
    type("SELECT 1;\n\nSELECT id,\n  amont\nFROM x");
    const box = screen.getByRole("textbox", { name: "SQL query editor" });
    box.setSelectionRange(box.value.length, box.value.length);
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    fireEvent.click(await screen.findByRole("button", { name: "Go to line 4" }));
    expect(box.selectionStart).toBe(box.value.indexOf("amont"));
    expect(container.querySelector(".havn-sql-line.marked")).toHaveTextContent("4 amont");
    type("SELECT 1;\n\nSELECT id,\n  amount\nFROM x");
    expect(container.querySelector(".havn-sql-line.marked")).toBeNull();
  });

  it("keeps the result across a tab switch", async () => {
    const QueryPanel = await freshPanel();
    const first = await mount(QueryPanel);
    runQuery.mockResolvedValueOnce(result(["kept"]));
    type("SELECT 'kept' AS v");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    expect(await screen.findByText("kept")).toBeInTheDocument();
    first.unmount();

    await mount(QueryPanel);
    expect(screen.getByText("kept")).toBeInTheDocument();
  });

  it("picks up a run that finishes while the panel is unmounted", async () => {
    const QueryPanel = await freshPanel();
    const first = await mount(QueryPanel);
    const pending = deferred();
    runQuery.mockReturnValueOnce(pending.promise);
    type("SELECT 'late' AS v");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    first.unmount();

    await mount(QueryPanel);
    // Still running: the panel says so and offers Cancel, not a second Run.
    expect(screen.getByRole("status")).toHaveTextContent("Running query");
    expect(screen.getByRole("button", { name: "Cancel query" })).toBeInTheDocument();
    await act(async () => { pending.resolve(result(["late"])); });
    expect(await screen.findByText("late")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run query" })).toBeInTheDocument();
  });

  it("applies the automatic LIMIT when LIMIT only appears in a comment", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockResolvedValue(result(["a"]));
    type("SELECT * FROM big -- TODO add a limit");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(1));
    expect(runQuery.mock.calls[0][2].limit).toBe(1000);

    await screen.findByText("a");
    type("SELECT * FROM big LIMIT 5");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(2));
    expect(runQuery.mock.calls[1][2].limit).toBeUndefined();
  });

  it("says why rows are missing and reruns without the limit on request", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockResolvedValueOnce(result(["a", "b"], { truncated: true }));
    type("SELECT * FROM big");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    expect(await screen.findByText(/LIMIT 1000 is on/)).toBeInTheDocument();

    runQuery.mockResolvedValueOnce(result(["a", "b", "c"]));
    fireEvent.click(screen.getByRole("button", { name: "Run without limit" }));
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(2));
    expect(runQuery.mock.calls[1][2].limit).toBeUndefined();
    expect(await screen.findByText("c")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^LIMIT 1000/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("runs from a parameter box on Enter", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockResolvedValueOnce(result(["p"]));
    type("SELECT $day AS v");
    const box = screen.getByLabelText("Value for parameter day");
    fireEvent.change(box, { target: { value: "2024-01-01" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(runQuery).toHaveBeenCalledTimes(1));
    expect(runQuery.mock.calls[0][2].params).toEqual({ day: "2024-01-01" });
  });

  it("shows the results again when an Explain fails after a plan was open", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockResolvedValueOnce(result(["row-under-plan"]));
    type("SELECT 1 AS v");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    await screen.findByText("row-under-plan");

    explainQuery.mockResolvedValueOnce({ plan: {}, raw: "" });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByTestId("plan")).toBeInTheDocument();
    expect(screen.queryByText("row-under-plan")).not.toBeInTheDocument();

    explainQuery.mockRejectedValueOnce(new Error("Parser Error"));
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Parser Error");
    expect(screen.getByText("row-under-plan")).toBeInTheDocument();
  });
});

describe("QueryPanel editor actions", () => {
  it("drops a Format result when the text changed during the round trip", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    const pending = deferred();
    formatSql.mockReturnValueOnce(pending.promise);
    type("select 1");
    fireEvent.click(screen.getByRole("button", { name: /^Format/ }));
    type("select 2");
    await act(async () => { pending.resolve({ formatted: "SELECT\n  1" }); });
    expect(editor().value).toBe("select 2");
  });

  it("lists every history entry and gives focus back to History on Escape", async () => {
    const entries = Array.from({ length: 30 }, (_, i) => ({ sql: `SELECT ${i}`, ts: new Date().toISOString() }));
    localStorage.setItem("havn_query_history", JSON.stringify(entries));
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    const historyBtn = screen.getByRole("button", { name: "Query history" });
    fireEvent.click(historyBtn);
    expect(screen.getByTitle("SELECT 29")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTitle("SELECT 29")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(historyBtn);
  });

  it("asks for a second click before clearing the history", async () => {
    localStorage.setItem("havn_query_history", JSON.stringify([{ sql: "SELECT 1", ts: new Date().toISOString() }]));
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.getByTitle("SELECT 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear all 1?" }));
    expect(screen.queryByTitle("SELECT 1")).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("havn_query_history"))).toEqual([]);
  });

  it("finds what was run before signing out, failed or not", async () => {
    getQueryHistory.mockResolvedValue({ saved: [], days: 14, history: [
      { sql: "SELECT nope", ts: new Date().toISOString(), status: "failed", error: "Binder Error: no column nope" },
      { sql: "SELECT 2", ts: new Date().toISOString(), status: "ok", rows: 1200, duration_ms: 31 },
    ] });
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    expect(screen.getByText("Failed: Binder Error: no column nope")).toBeInTheDocument();
    expect(screen.getByText(/rows · 31 ms/)).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("SELECT 2"));
    expect(editor().value).toBe("SELECT 2");
  });

  it("keeps a query that failed", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    runQuery.mockRejectedValueOnce(new Error("Error (400): no table x"));
    type("SELECT * FROM x");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Run query" })); });
    expect(runQuery.mock.calls[0][2].remember).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    expect(screen.getByText(/^Failed: .*no table x/)).toBeInTheDocument();
  });

  it("saves a query under a name, opens it, and deletes it after a second click", async () => {
    saveQuery.mockImplementation((name, sql) => Promise.resolve({ name, sql, saved_at: "x" }));
    deleteSavedQuery.mockResolvedValue({});
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    type("SELECT 42");
    fireEvent.click(screen.getByRole("button", { name: "Saved queries" }));
    fireEvent.change(screen.getByLabelText("Name for this query"), { target: { value: "Answer" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save" })); });
    expect(saveQuery).toHaveBeenCalledWith("Answer", "SELECT 42", false);
    type("SELECT 1");
    fireEvent.click(screen.getByTitle("SELECT 42"));
    expect(editor().value).toBe("SELECT 42");
    fireEvent.click(screen.getByRole("button", { name: "Saved queries" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete Answer" }));
    expect(deleteSavedQuery).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Delete Answer" })); });
    expect(deleteSavedQuery).toHaveBeenCalledWith("Answer");
    expect(screen.queryByTitle("SELECT 42")).toBeNull();
  });

  it("shows a failed CSV export inline, not only in the output panel", async () => {
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    exportCsv.mockRejectedValueOnce(new Error("Error (400): Catalog Error: no table big"));
    type("SELECT * FROM big");
    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Export failed: Error (400): Catalog Error");
  });

  it("makes a query of a table pressed in the sidebar while nothing is written", async () => {
    listTables.mockResolvedValue([{ schema: "gold", name: "orders" }]);
    const QueryPanel = await freshPanel();
    await mount(QueryPanel);
    fireEvent.click(await screen.findByTitle(/^Insert gold\.orders/));
    expect(editor().value.replace(/\s+/g, " ")).toBe("SELECT * FROM gold.orders");
  });
});

describe("QueryPanel with several statements", () => {
  it("runs the one the cursor is in, or the marked text", async () => {
    runQuery.mockResolvedValue(result(["a"]));
    await mount(await freshPanel());
    type("SELECT 1;\nSELECT 2;\nSELECT 3");
    const run = async (from, to = from) => {
      editor().setSelectionRange(from, to);
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Run query" })); });
      return runQuery.mock.lastCall[0];
    };
    expect(await run(14)).toBe("SELECT 2");
    expect(screen.getByRole("button", { name: /statement 2 of 3/ })).toBeTruthy();
    expect(await run(2)).toBe("SELECT 1");
    expect(await run(20, 28)).toBe("SELECT 3");
  });
});

describe("dropping a table", () => {
  const open = async (props) => {
    listTables.mockResolvedValue([{ schema: "scratch", name: "try_1", type: "BASE TABLE" }]);
    await mount(await freshPanel(), props);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show columns of scratch.try_1" })); });
  };

  it("is there for an administrator only", async () => {
    await open();
    expect(screen.queryByRole("button", { name: "Drop scratch.try_1" })).toBeNull();
  });

  it("asks first, says what reads it, and leaves it on a no", async () => {
    aboutDropping.mockResolvedValue({ is_view: false, built_by: null, keeps_history: false, loaded_by: [], read_by: ["gold.sales"] });
    dropTable.mockResolvedValue({ status: "dropped" });
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    await open({ canDrop: true, showConfirm });
    const press = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Drop scratch.try_1" })); });
    await press();
    expect(showConfirm.mock.calls[0][1]).toMatch(/cannot be undone.*gold\.sales/);
    expect(dropTable).not.toHaveBeenCalled();
    await press();
    expect(dropTable).toHaveBeenCalledWith("scratch", "try_1");
  });
});

describe("a query that was stopped", () => {
  it("leaves nothing of the query before, says so where the rows would be, and is not a failure", async () => {
    await mount(await freshPanel());
    runQuery.mockResolvedValueOnce(result(["of the first"]));
    type("SELECT 1");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    await screen.findByText("of the first");

    const pending = deferred();
    runQuery.mockReturnValueOnce(pending.promise);
    type("SELECT heavy");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel query" }));
    await act(async () => { pending.reject(Object.assign(new Error("gone"), { name: "AbortError" })); });
    expect(screen.queryByText("of the first")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/^Query cancelled after /);
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    expect(screen.getByText("Query cancelled")).toBeInTheDocument();
    expect(screen.queryByText(/^Failed/)).toBeNull();
  });

  it("says who stopped it", async () => {
    await mount(await freshPanel());
    runQuery.mockRejectedValueOnce(Object.assign(new Error("The query was stopped by kari"), { status: 409 }));
    type("SELECT heavy");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Run query" })); });
    expect(screen.getByRole("status")).toHaveTextContent(/^The query was stopped by kari after /);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("what a query took, and what others ran", () => {
  it("runs the query to measure it when asked, not before", async () => {
    await mount(await freshPanel());
    type("SELECT 1");
    explainQuery.mockResolvedValueOnce({ plan: {}, raw: "" });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    fireEvent.click(await screen.findByText("measure"));
    expect(profileQuery).toHaveBeenCalledWith("SELECT 1", undefined);
  });

  it("lists everybody's queries with who, for who may", async () => {
    getEverybodysQueries.mockResolvedValue({ days: 14, history: [{ sql: "SELECT theirs", who: "kari", status: "ok", rows: 3, duration_ms: 12000, ts: new Date().toISOString() }] });
    await mount(await freshPanel());
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    expect(getEverybodysQueries).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Everybody's" }));
    expect(await screen.findByText("kari")).toBeInTheDocument();
    expect(screen.getByText("3 rows · 12.0 s")).toBeInTheDocument();
  });
});

describe("several queries", () => {
  const tabs = () => screen.getAllByRole("tab").map((t) => t.textContent);

  it("opens See rows beside what is written, and finds it again the next time", async () => {
    await mount(await freshPanel());
    type("SELECT mine FROM hr.pay");
    runQuery.mockResolvedValue(result(["row"]));
    const see = () => act(async () => {
      window.__havn_prefill_query = { sql: "SELECT * FROM gold.orders", name: "orders", run: true };
      window.dispatchEvent(new Event("havn-prefill-query"));
    });
    await see();
    expect(tabs()).toEqual(["pay", "orders"]);
    expect(await screen.findByText("row")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "pay" }));
    expect(editor().value).toBe("SELECT mine FROM hr.pay");
    await see();
    expect(tabs()).toEqual(["pay", "orders"]);
    expect(runQuery).toHaveBeenCalledTimes(2);
  });

  it("keeps them over a reload, with their names, and puts a closed one in History", async () => {
    const view = await mount(await freshPanel());
    type("SELECT 1");
    fireEvent.click(screen.getByRole("button", { name: "New query" }));
    type("SELECT 2");
    fireEvent.doubleClick(screen.getByRole("tab", { name: "Query 2" }));
    const name = screen.getByLabelText("Name of this query");
    fireEvent.change(name, { target: { value: "Bonus" } });
    fireEvent.keyDown(name, { key: "Enter" });
    fireEvent.blur(name);
    view.unmount();

    await mount(await freshPanel());
    expect(tabs()).toEqual(["Query 1", "Bonus"]);
    expect(editor().value).toBe("SELECT 2");
    fireEvent.click(screen.getByRole("button", { name: "Close Bonus" }));
    expect(tabs()).toEqual(["Query 1"]);
    expect(editor().value).toBe("SELECT 1");
    fireEvent.click(screen.getByRole("button", { name: "Query history" }));
    expect(screen.getByTitle("SELECT 2")).toBeInTheDocument();
  });

  it("runs them at the same time, each with its own answer", async () => {
    await mount(await freshPanel());
    const slow = deferred();
    runQuery.mockReturnValueOnce(slow.promise);
    type("SELECT slow");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    fireEvent.click(screen.getByRole("button", { name: "New query" }));
    runQuery.mockResolvedValueOnce(result(["quick one"]));
    type("SELECT quick");
    fireEvent.click(screen.getByRole("button", { name: "Run query" }));
    expect(await screen.findByText("quick one")).toBeVisible();
    await act(async () => { slow.resolve(result(["slow one"])); });
    expect(screen.getByText("slow one")).not.toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: "Query 1" }));
    expect(screen.getByText("slow one")).toBeVisible();
  });
});
