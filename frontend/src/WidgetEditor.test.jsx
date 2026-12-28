import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, cleanup, waitFor } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    listTables: vi.fn(() => Promise.resolve([])),
    describeTable: vi.fn(() => Promise.resolve({ columns: [] })),
    sampleTable: vi.fn(() => Promise.resolve(null)),
    runQuery: vi.fn(() => Promise.resolve({ columns: [], rows: [] })),
  },
}));
// Charts measure the DOM; the editor's save/close logic is what is under test.
vi.mock("./ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));

const { api } = await import("./api");
const { default: DashboardContext } = await import("./DashboardContext");
const { default: WidgetEditor } = await import("./WidgetEditor");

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
    api.runQuery.mockClear();
    await renderEditor(KPI);
    expect(screen.getByText("42")).toBeTruthy();
    expect(screen.getByText("KPI Settings")).toBeTruthy();
    expect(api.runQuery).not.toHaveBeenCalled();
  });

  it("runs a saved query that has no numbers on the dashboard", async () => {
    api.runQuery.mockResolvedValueOnce(SHOWN);
    await renderEditor(KPI);
    expect(api.runQuery).toHaveBeenCalledWith("SELECT 1");
    expect(await screen.findByText("42")).toBeTruthy();
  });

  it("keeps the newest answer when an earlier one comes last, and the old numbers until then", async () => {
    ctx.widgetData = { w1: SHOWN };
    const done = [];
    api.runQuery.mockImplementation(() => new Promise((resolve) => done.push(resolve)));
    await renderEditor(KPI);
    const query = screen.getByDisplayValue("SELECT 1");
    fireEvent.keyDown(query, { key: "Enter", ctrlKey: true });
    fireEvent.keyDown(query, { key: "Enter", ctrlKey: true });
    expect(screen.getByText("42")).toBeTruthy();
    await act(async () => done[1]({ columns: ["total"], rows: [[2]], row_count: 1 }));
    await act(async () => done[0]({ columns: ["total"], rows: [[1]], row_count: 1 }));
    expect(screen.getByText("2")).toBeTruthy();
    api.runQuery.mockImplementation(() => Promise.resolve({ columns: [], rows: [] }));
  });

  it("has the style settings of a chart made with SQL", async () => {
    ctx.widgetData = { w1: { columns: ["month", "total"], rows: [["jan", 1], ["feb", 2]], row_count: 2 } };
    await renderEditor({ ...EXISTING, widget_type: "chart", chart_type: "gauge" });
    expect(screen.getByText("Lowest, highest and target")).toBeTruthy();
    expect(screen.queryByText("Reference Lines")).toBeNull();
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
});

describe("WidgetEditor", () => {  it("stays open with the settings intact when the save fails", async () => {
    ctx.updateWidget.mockResolvedValue(null);
    await renderEditor(EXISTING);
    fireEvent.change(screen.getByPlaceholderText("Widget title"), { target: { value: "Orders by day" } });

    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Changes not saved");
    expect(onClose).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText("Widget title")).toHaveValue("Orders by day");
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

    fireEvent.keyDown(screen.getByPlaceholderText("Widget title"), { key: "Escape" });

    expect(confirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("asks before Escape throws edits away", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await renderEditor(EXISTING);
    const titleInput = screen.getByPlaceholderText("Widget title");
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
    fireEvent.change(screen.getByPlaceholderText("Widget title"), { target: { value: "Money in" } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });

    const [id, saved] = ctx.updateWidget.mock.calls[0];
    expect(id).toBe("w5");
    expect(saved).toMatchObject({ widget_type: "chart", chart_type: "bar", title: "Money in" });
    // It still shows the answer: no SQL of its own was written over it.
    expect(saved).not.toHaveProperty("sql_query");
    expect(saved).not.toHaveProperty("source");
  });

  it("asks with the app's confirm dialog when it has one", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const showConfirm = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    await renderEditor(EXISTING, { showConfirm });
    const titleInput = screen.getByPlaceholderText("Widget title");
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
    api.runQuery.mockClear();
    await renderEditor({ ...EXISTING, widget_type: "text", sql_query: "Old words" });
    expect(screen.getByLabelText("Content")).toHaveValue("Old words");
    expect(api.runQuery).not.toHaveBeenCalled();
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
