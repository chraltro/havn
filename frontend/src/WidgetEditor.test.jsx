import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, cleanup, waitFor } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
    listTables: vi.fn(() => Promise.resolve([])),
    describeTable: vi.fn(() => Promise.resolve({ columns: [] })),
    sampleTable: vi.fn(() => Promise.resolve(null)),
    runQuery: vi.fn(() => Promise.resolve({ columns: [], rows: [] })),
    previewWidget: vi.fn(() => Promise.resolve({ columns: [], rows: [] })),
    widgetSource: vi.fn(),
  },
}));
// Charts measure the DOM; the editor's save/close logic is what is under test.
vi.mock("./ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));

const { api } = await import("./api");
const { default: DashboardContext } = await import("./DashboardContext");
const { default: WidgetEditor } = await import("./WidgetEditor");
const { ruleStyle } = await import("./charts/rules");

// An existing SQL widget opens in SQL mode.
const EXISTING = {
  id: "w1", widget_type: "table", chart_type: null, title: "Orders", sql_query: "SELECT 1",
  config: {}, position: { x: 1, y: 1, w: 8, h: 4 }, cache_ttl: 0,
};
const NEW_TEXT = {
  widget_type: "text", chart_type: null, title: "", sql_query: "", config: { page_id: "main" },
  position: { x: 1, y: 1, w: 6, h: 3 }, filters: [], cache_ttl: 0, sort_order: 0, _fromVisual: true,
};

let ctx;
let onClose;
let onSave;

// Settles the editor's mount-time table list load inside act().
async function renderEditor(widget, props = {}) {
  const result = render(
    <DashboardContext.Provider value={ctx}>
      <WidgetEditor widget={widget} onClose={onClose} onSave={onSave} {...props} />
    </DashboardContext.Provider>,
  );
  await act(async () => {});
  return result;
}

beforeEach(() => {
  ctx = {
    dashboard: { id: "d1", settings: {} },
    addWidget: vi.fn(),
    updateWidget: vi.fn(),
    refreshWidget: vi.fn(),
  };
  onClose = vi.fn();
  onSave = vi.fn();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the preview", () => {
  const KPI = { ...EXISTING, widget_type: "kpi" };
  const SHOWN = { columns: ["total"], rows: [[42]], row_count: 1 };

  it("opens with what the dashboard shows, and with the settings that go with it", async () => {
    ctx.widgetData = { w1: SHOWN };
    api.previewWidget.mockClear();
    await renderEditor(KPI);
    expect(screen.getByText("42")).toBeTruthy();
    expect(screen.getByText("KPI Settings")).toBeTruthy();
    expect(api.previewWidget).not.toHaveBeenCalled();
  });

  it("runs a saved query that has no numbers on the dashboard", async () => {
    api.previewWidget.mockResolvedValueOnce(SHOWN);
    ctx.period = "2026-03";
    ctx.globalFilters = { who: "South" };
    await renderEditor(KPI);
    // With the period and the filters of the dashboard, so that the number is the one the page shows.
    expect(api.previewWidget).toHaveBeenCalledWith("d1", expect.objectContaining({ widget_id: "w1", sql_query: "SELECT 1", period: "2026-03", filters: { who: "South" } }));
    expect(await screen.findByText("42")).toBeTruthy();
  });

  it("keeps the newest answer when an earlier one comes last, and the old numbers until then", async () => {
    ctx.widgetData = { w1: SHOWN };
    const done = [];
    api.previewWidget.mockImplementation(() => new Promise((resolve) => done.push(resolve)));
    await renderEditor(KPI);
    const query = screen.getByDisplayValue("SELECT 1");
    fireEvent.keyDown(query, { key: "Enter", ctrlKey: true });
    fireEvent.keyDown(query, { key: "Enter", ctrlKey: true });
    expect(screen.getByText("42")).toBeTruthy();
    await act(async () => done[1]({ columns: ["total"], rows: [[2]], row_count: 1 }));
    await act(async () => done[0]({ columns: ["total"], rows: [[1]], row_count: 1 }));
    expect(screen.getByText("2")).toBeTruthy();
    api.previewWidget.mockImplementation(() => Promise.resolve({ columns: [], rows: [] }));
  });

  it("has the style settings of a chart made with SQL", async () => {
    ctx.widgetData = { w1: { columns: ["month", "total"], rows: [["jan", 1], ["feb", 2]], row_count: 2 } };
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "gauge" });
    expect(screen.getByText("Lowest, highest and target")).toBeTruthy();
    expect(screen.queryByText("Reference Lines")).toBeNull();
  });

  it("gives all bars one color, and one its own, without a field for each name", async () => {
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    ctx.widgetData = { w1: { columns: ["who", "total"], rows: [["a", 1], ["b", 2], ["c", 3]], row_count: 3 } };
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "hbar" });
    fireEvent.click(screen.getByRole("button", { name: "Series Colors" }));
    expect(screen.queryByLabelText("b")).toBeNull();
    fireEvent.change(screen.getByLabelText("All bars"), { target: { value: "#12355b" } });
    fireEvent.change(screen.getByLabelText("+ Give one bar its own color"), { target: { value: "b" } });
    fireEvent.change(screen.getByLabelText("b"), { target: { value: "#ff0000" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
    expect(ctx.updateWidget.mock.lastCall[1].config.seriesColors).toEqual({ total: "#12355b", b: "#ff0000" });
  });

  it("saves the names that have a color, but not the few that a filter has left", async () => {
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    const rows = [["2026-01-01", "North", 1], ["2026-01-01", "South", 2], ["2026-02-01", "North", 3], ["2026-02-01", "South", 4]];
    ctx.widgetData = { w1: { columns: ["month", "who", "n"], rows, row_count: 4 } };
    const save = async () => {
      await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "stacked" });
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
      cleanup();
      return ctx.updateWidget.mock.lastCall[1].config.colorNames;
    };
    expect(await save()).toEqual(["North", "South"]);
    ctx.globalFilters = { who: "South" };
    expect(await save()).toBeUndefined();
    ctx.globalFilters = {};
  });

  it("writes numbers by a pattern, and a table by the column", async () => {
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    ctx.widgetData = { w1: { columns: ["day", "total"], rows: [["2026-03-05", 1234567]], row_count: 1 } };
    await renderEditor({ ...EXISTING, widget_type: "table" });
    fireEvent.change(screen.getByLabelText("Column to format"), { target: { value: "total" } });
    fireEvent.change(screen.getByLabelText("Number format"), { target: { value: "own" } });
    const field = screen.getByLabelText("Pattern");
    fireEvent.change(field, { target: { value: "" } });
    expect(field).toHaveValue("");
    fireEvent.change(field, { target: { value: "#,##0.0,," } });
    expect(screen.getByText("1.2")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Column to format"), { target: { value: "day" } });
    fireEvent.change(screen.getByLabelText("Date format"), { target: { value: "DD.MM.YYYY" } });
    expect(screen.getByText("05.03.2026")).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
    expect(ctx.updateWidget.mock.lastCall[1].config.columnFormats).toEqual({ total: { format: "#,##0.0,," }, day: { date: "DD.MM.YYYY" } });
  });
});

describe("WidgetEditor table loading", () => {
  const NEW_CHART = {
    widget_type: "chart", chart_type: "bar", title: "", sql_query: "", config: { page_id: "main" },
    position: { x: 1, y: 1, w: 6, h: 3 }, filters: [], cache_ttl: 0, sort_order: 0,
  };

  afterEach(() => {
    api.listTables.mockImplementation(() => Promise.resolve([]));
    api.describeTable.mockImplementation(() => Promise.resolve({ columns: [] }));
  });

  it("shows a failed column load, and does not keep the previous table's columns", async () => {
    api.listTables.mockResolvedValue([{ schema: "silver", name: "a" }, { schema: "silver", name: "b" }]);
    api.describeTable.mockImplementation((schema, name) => (
      name === "a" ? Promise.resolve({ columns: [{ name: "col_a", type: "INTEGER" }] }) : Promise.reject(new Error("no such table"))
    ));
    await renderEditor(NEW_CHART);

    fireEvent.click(screen.getByRole("button", { name: /^.?\s*a$/ }));
    await act(async () => {});
    expect(screen.getByText("col_a")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^.?\s*b$/ }));
    await act(async () => {});
    expect(screen.getByRole("alert").textContent).toContain("Could not load silver.b: no such table");
    expect(screen.queryByText("col_a")).toBeNull();
  });

  it("adds up a number that was just chosen", async () => {
    api.listTables.mockResolvedValue([{ schema: "silver", name: "a" }]);
    api.describeTable.mockResolvedValue({ columns: [{ name: "shop", type: "VARCHAR" }, { name: "actual_tnok", type: "DOUBLE" }, { name: "order_id", type: "INTEGER" }] });
    await renderEditor(NEW_CHART);
    fireEvent.click(screen.getByRole("button", { name: /^.?\s*a$/ }));
    await act(async () => {});
    for (const name of ["shop", "actual_tnok", "order_id"]) fireEvent.click(screen.getByText(name).parentElement.querySelector("input"));
    const chosen = screen.getAllByRole("combobox").filter((s) => [...s.options].some((o) => o.value === "SUM")).map((s) => s.value);
    expect(chosen).toEqual(["SUM", ""]);
  });
});

describe("WidgetEditor", () => {
  it("stays open with the settings intact when the save fails", async () => {
    ctx.updateWidget.mockResolvedValue(null);
    await renderEditor(EXISTING);
    fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "Orders by day" } });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Changes not saved");
    expect(onClose).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue("Orders by day");
  });

  it("adds the widget once on a double click", async () => {
    let resolveAdd;
    ctx.addWidget.mockImplementation(() => new Promise(r => { resolveAdd = r; }));
    await renderEditor(NEW_TEXT);
    const button = screen.getByRole("button", { name: "Add to dashboard" });

    fireEvent.click(button);
    fireEvent.click(button);

    expect(ctx.addWidget).toHaveBeenCalledTimes(1);
    expect(button).toBeDisabled();
    await act(async () => resolveAdd({ id: "w9" }));
    expect(ctx.refreshWidget).toHaveBeenCalledWith("w9");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape straight away when nothing changed", async () => {
    const confirm = vi.spyOn(window, "confirm");
    await renderEditor(EXISTING);

    fireEvent.keyDown(screen.getByRole("textbox", { name: "Title" }), { key: "Escape" });

    expect(confirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("asks before Escape throws edits away", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await renderEditor(EXISTING);
    const titleInput = screen.getByRole("textbox", { name: "Title" });
    fireEvent.change(titleInput, { target: { value: "Renamed" } });

    fireEvent.keyDown(titleInput, { key: "Escape" });
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
    expect(titleInput).toHaveValue("Renamed");

    confirm.mockReturnValue(true);
    fireEvent.keyDown(titleInput, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("opens chart style sections from the keyboard", async () => {
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "bar" });
    const palette = screen.getByRole("button", { name: "Palette" });
    expect(palette).toHaveAttribute("aria-expanded", "false");

    fireEvent.keyDown(palette, { key: "Enter" });

    expect(palette).toHaveAttribute("aria-expanded", "true");
  });

  it("leaves keyboard focus rings alone", async () => {
    await renderEditor(EXISTING);
    expect(document.getElementById("havn-widget-editor-focus-fix")).toBeNull();
    expect(screen.getByRole("button", { name: "SQL" }).style.outline).toBe("");
    expect(screen.getByRole("button", { name: /Table/ }).style.outline).toBe("");
  });

  it("changes the chart of a saved answer without giving it a table", async () => {
    const answer = {
      id: "w5", widget_type: "chart", chart_type: "line", title: "", sql_query: "", source: "answer", source_ref: "revenue",
      config: {}, position: { x: 1, y: 1, w: 8, h: 4 }, cache_ttl: 0,
    };
    ctx.widgetData = {};
    ctx.updateWidget.mockResolvedValue({ ...answer, chart_type: "bar" });
    await renderEditor(answer);
    fireEvent.click(screen.getByRole("button", { name: "Bar" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Title" }), { target: { value: "Money in" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });

    const [id, saved] = ctx.updateWidget.mock.calls[0];
    expect(id).toBe("w5");
    expect(saved).toMatchObject({ widget_type: "chart", chart_type: "bar", title: "Money in" });
    // It still shows the answer: no SQL of its own was written over it.
    expect(saved).not.toHaveProperty("sql_query");
    expect(saved).not.toHaveProperty("source");
  });

  it("asks nothing after a look at the other tab, and keeps the query", async () => {
    const confirm = vi.spyOn(window, "confirm");
    await renderEditor(EXISTING);
    fireEvent.click(screen.getByRole("button", { name: "Visual" }));
    fireEvent.click(screen.getByRole("button", { name: "SQL" }));
    expect(screen.getByRole("textbox", { name: "SQL Query" })).toHaveValue("SELECT 1");
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Title" }), { key: "Escape" });
    expect(confirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows the query behind a saved answer, and where it is calculated", async () => {
    const answer = { ...EXISTING, id: "w5", widget_type: "chart", chart_type: "line", title: "", sql_query: "", source: "answer", source_ref: "revenue" };
    ctx.widgetData = { w5: { columns: ["month", "revenue"], rows: [["2026-01-01", 1]], tile: { title: "Revenue per month" } } };
    api.widgetSource.mockResolvedValue({ sql: "SELECT month, revenue FROM gold.sales", models: [{ name: "gold.sales", file: "transform/gold/sales.sql" }] });
    await renderEditor(answer);
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveAttribute("placeholder", "Revenue per month");
    fireEvent.click(screen.getByRole("button", { name: "SQL" }));
    expect(await screen.findByText("SELECT month, revenue FROM gold.sales")).toBeInTheDocument();
    expect(api.widgetSource).toHaveBeenCalledWith("d1", "w5");
    expect(screen.getByRole("link", { name: "gold.sales" })).toHaveAttribute("href", "/build?file=transform%2Fgold%2Fsales.sql");
    fireEvent.click(screen.getByRole("button", { name: "Start from this query" }));
    expect(screen.getByRole("textbox", { name: "SQL Query" })).toHaveValue("SELECT month, revenue FROM gold.sales");
  });

  it("opens the query that is saved, and leaves it alone in the builder until something is changed there", async () => {
    const built = { table: { schema: "gold", name: "sales" }, selectedColumns: [{ name: "customer", type: "VARCHAR" }], columnDisplayNames: { city: "City" } };
    const mine = "SELECT city, sum(revenue) AS revenue FROM gold.sales JOIN gold.city USING (id) GROUP BY 1";
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "bar", sql_query: mine, config: { _visual: built } });
    expect(screen.getByRole("textbox", { name: "SQL Query" })).toHaveValue(mine);
    fireEvent.click(screen.getByRole("button", { name: "Visual" }));
    expect(screen.getByText(/written by hand/)).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
    const saved = ctx.updateWidget.mock.calls.at(-1)[1];
    expect(saved.sql_query).toBe(mine);
    expect(saved.config._visual.table).toBeUndefined();
    expect(saved.config._visual.columnDisplayNames).toEqual({ city: "City" });
  });

  it("names every choice on a column, and keeps how a column is read", async () => {
    api.listTables.mockResolvedValue([{ schema: "gold", name: "sales" }]);
    api.describeTable.mockResolvedValue({ columns: [{ name: "year", type: "INTEGER" }, { name: "region", type: "VARCHAR" }] });
    ctx.addWidget.mockResolvedValue({ id: "w9" });
    await renderEditor({ ...NEW_TEXT, widget_type: "chart", chart_type: "bar", config: {} });
    fireEvent.click(screen.getByRole("button", { name: /^.?\s*sales$/ }));
    await act(async () => {});
    if (!screen.queryByRole("combobox", { name: "year: Summarize" })) fireEvent.click(screen.getByText("year"));
    const summarize = screen.getByRole("combobox", { name: "year: Summarize" });
    expect(screen.getAllByText("Summarize").length).toBeGreaterThan(0);
    fireEvent.change(summarize, { target: { value: "" } });
    // The rest of a column is folded, so that no other column moves when one is chosen.
    expect(screen.queryByRole("combobox", { name: "year: Read as" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "year: More" }));
    fireEvent.change(screen.getByRole("combobox", { name: "year: Read as" }), { target: { value: "category" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add to dashboard" })); });
    expect(ctx.addWidget.mock.calls[0][0].config._visual.readAs).toEqual({ year: "category" });
    api.listTables.mockImplementation(() => Promise.resolve([]));
    api.describeTable.mockImplementation(() => Promise.resolve({ columns: [] }));
  });

  it("shows the SQL without leaving the builder, and keeps the names when somebody goes on in SQL", async () => {
    api.listTables.mockResolvedValue([{ schema: "gold", name: "sales" }]);
    api.describeTable.mockResolvedValue({ columns: [{ name: "region", type: "VARCHAR" }] });
    ctx.addWidget.mockResolvedValue({ id: "w9" });
    await renderEditor({ ...NEW_TEXT, widget_type: "table", config: {} });
    fireEvent.click(screen.getByRole("button", { name: /^.?\s*sales$/ }));
    await act(async () => {});
    if (!screen.queryByRole("button", { name: "region: More" })) fireEvent.click(screen.getByText("region"));
    fireEvent.click(screen.getByRole("button", { name: "region: More" }));
    fireEvent.change(screen.getByRole("textbox", { name: "region: Shown as" }), { target: { value: "Where" } });
    fireEvent.click(screen.getByRole("button", { name: "View SQL" }));
    expect(screen.getByLabelText("SQL").textContent).toMatch(/SELECT/);
    expect(screen.getByRole("button", { name: "region: More" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Go on in SQL" }));
    expect(screen.queryByRole("button", { name: "region: More" })).toBeNull();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add to dashboard" })); });
    expect(ctx.addWidget.mock.calls[0][0].config._visual.columnDisplayNames).toEqual({ region: "Where" });
    api.listTables.mockImplementation(() => Promise.resolve([]));
    api.describeTable.mockImplementation(() => Promise.resolve({ columns: [] }));
  });

  it("keeps the colors and formats of a column that gets another name in the SQL", async () => {
    ctx.widgetData = { w1: { columns: ["customer", "revenue"], rows: [["A", 1]], row_count: 1 } };
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "hbar", config: { seriesColors: { revenue: "#12355b" } } });
    api.previewWidget.mockResolvedValueOnce({ columns: ["customer", "net_revenue"], rows: [["A", 2]], row_count: 1 });
    const query = screen.getByDisplayValue("SELECT 1");
    await act(async () => { fireEvent.keyDown(query, { key: "Enter", ctrlKey: true }); });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
    expect(ctx.updateWidget.mock.calls.at(-1)[1].config.seriesColors).toEqual({ net_revenue: "#12355b" });
  });

  it("starts a rule in a color of the dashboard, and without a number, so that it colors nothing", async () => {
    ctx.widgetData = { w1: { columns: ["n"], rows: [[42]], row_count: 1 } };
    ctx.updateWidget.mockResolvedValue({ id: "w1" });
    await renderEditor(EXISTING);
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
    const [rule] = ctx.updateWidget.mock.calls.at(-1)[1].config.conditionalRules;
    expect(rule.value).toBeUndefined();
    expect(ruleStyle([rule], ["n"], 42)).toBeUndefined();
  });

  it("asks with the app's confirm dialog when it has one", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    await renderEditor(EXISTING, { showConfirm });
    const titleInput = screen.getByRole("textbox", { name: "Title" });
    fireEvent.change(titleInput, { target: { value: "Renamed" } });

    fireEvent.keyDown(titleInput, { key: "Escape" });
    await waitFor(() => expect(showConfirm).toHaveBeenCalledTimes(1));
    expect(showConfirm).toHaveBeenCalledWith("Discard changes", "Discard your changes to this widget?", "Discard", true);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.keyDown(titleInput, { key: "Escape" });
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(confirm).not.toHaveBeenCalled();
  });

  it("adds nothing until there is something to show", async () => {
    await renderEditor({ ...NEW_TEXT, widget_type: "image" });
    expect(screen.getByRole("button", { name: "Add to dashboard" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Picture"), { target: { value: "https://example.com/logo.png" } });
    expect(screen.getByRole("button", { name: "Add to dashboard" })).toBeEnabled();
    cleanup();
    await renderEditor({ ...NEW_TEXT, widget_type: "chart", chart_type: "bar" });
    expect(screen.getByRole("button", { name: "Add to dashboard" })).toBeDisabled();
  });

  it("shows a note as it is written, and saves it without a title of its own making", async () => {
    ctx.addWidget.mockResolvedValue({ id: "n1" });
    await renderEditor(NEW_TEXT);
    expect(screen.queryByText("Pick a table to get started")).toBeNull();
    fireEvent.change(screen.getByLabelText("Content"), { target: { value: "# Status\n**Up**" } });
    expect(screen.getByRole("heading", { name: "Status" })).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add to dashboard" })); });
    expect(ctx.addWidget.mock.calls[0][0]).toMatchObject({ widget_type: "text", title: "", sql_query: "", config: { content: "# Status\n**Up**" } });
  });

  it("keeps the text of an older note, which has it where a query would be", async () => {
    api.previewWidget.mockClear();
    await renderEditor({ ...EXISTING, widget_type: "text", sql_query: "Old words" });
    expect(screen.getByLabelText("Content")).toHaveValue("Old words");
    expect(api.previewWidget).not.toHaveBeenCalled();
  });

  it("has somewhere to say which picture a picture is", async () => {
    ctx.addWidget.mockResolvedValue({ id: "p1" });
    const { container } = await renderEditor({ ...NEW_TEXT, widget_type: "image" });
    fireEvent.change(screen.getByLabelText("Picture"), { target: { value: "https://example.com/logo.png" } });
    fireEvent.change(screen.getByLabelText("Size"), { target: { value: "cover" } });
    expect(container.querySelector("img").getAttribute("src")).toBe("https://example.com/logo.png");
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add to dashboard" })); });
    expect(ctx.addWidget.mock.calls[0][0].config).toMatchObject({ image_url: "https://example.com/logo.png", fit: "cover" });
  });
});
