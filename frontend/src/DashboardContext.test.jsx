import { describe, it, expect, vi, beforeEach } from "vitest";
import React from "react";
import { render, screen, act, cleanup } from "@testing-library/react";
import { choosePeriod, chosenPeriod, datesOf } from "./chosenPeriod";

const getDashboard = vi.fn();
const updateDashboard = vi.fn();
const addWidget = vi.fn();
const updateWidgetPositions = vi.fn();
const deleteWidget = vi.fn();
const updateWidget = vi.fn();
const updateWidgets = vi.fn();
const stepDashboard = vi.fn();
const queryDashboardBatch = vi.fn();

vi.mock("./api", async (real) => ({
  ...(await real()),
  api: {
    getDashboard: (...a) => getDashboard(...a),
    updateDashboard: (...a) => updateDashboard(...a),
    addWidget: (...a) => addWidget(...a),
    updateWidgetPositions: (...a) => updateWidgetPositions(...a),
    deleteWidget: (...a) => deleteWidget(...a),
    updateWidget: (...a) => updateWidget(...a),
    updateWidgets: (...a) => updateWidgets(...a),
    stepDashboard: (...a) => stepDashboard(...a),
    queryDashboardBatch: (...a) => queryDashboardBatch(...a),
  },
}));

const { DashboardProvider, useDashboard } = await import("./DashboardContext");

const CHART = { id: "w2", widget_type: "chart", title: "Sales", sql_query: "SELECT 1", config: {}, position: { x: 1, y: 3, w: 6, h: 4 } };
const DASH = {
  id: "d1", name: "Sales", description: "", layout: {}, filters: [], settings: {},
  widgets: [{ id: "w1", widget_type: "text", title: "Note", config: {}, position: { x: 1, y: 1, w: 6, h: 2 } }],
};

let ctx;
function Probe() {
  ctx = useDashboard();
  return null;
}

async function open() {
  render(<DashboardProvider><Probe /></DashboardProvider>);
  await act(() => ctx.loadDashboard("d1"));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, "error").mockImplementation(() => {});
  getDashboard.mockResolvedValue(structuredClone(DASH));
  updateDashboard.mockResolvedValue({ id: "d1" });
  deleteWidget.mockResolvedValue({ status: "deleted" });
  queryDashboardBatch.mockResolvedValue({ results: {} });
});

describe("asking for the widgets' data", () => {
  const later = () => act(() => new Promise((done) => setTimeout(done, 400)));

  it("leaves a dashboard that has just opened to its widgets, and asks for all of them when a filter changes", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART] });
    await open();
    await later();
    expect(queryDashboardBatch).not.toHaveBeenCalled();

    await act(async () => ctx.setFilter("region", "nord"));
    await later();
    expect(queryDashboardBatch).toHaveBeenCalledTimes(1);
    expect(queryDashboardBatch.mock.calls[0][1]).toEqual({ region: "nord" });
  });

  it("opens in the period last chosen, in either view, and reads it once", async () => {
    choosePeriod("d1", "2026-05");
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART] });
    await open();
    await act(() => ctx.refreshWidget("w2"));
    await later();
    expect(ctx.period).toBe("2026-05");
    expect(queryDashboardBatch.mock.calls.map((c) => c[3])).toEqual(["2026-05"]);
    await act(async () => ctx.setPeriod("all"));
    expect(chosenPeriod("d1")).toBe("all");
    // The dashboard's own is nothing chosen.
    choosePeriod("d1", "last12");
    cleanup();
    await open();
    expect(ctx.period).toBe("");
    localStorage.clear();
  });

  it("puts what the widgets ask for as they mount in one request, a screenful at a time from the top", async () => {
    const widgets = Array.from({ length: 10 }, (_, i) => ({ ...CHART, id: `m${i}`, position: { x: 1, y: 40 - 4 * i, w: 6, h: 4 } }));
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), id: "many", widgets });
    await open();
    await act(() => Promise.all(widgets.map((w) => ctx.refreshWidget(w.id))));
    const asked = queryDashboardBatch.mock.calls.map((c) => c[4].widgets);
    expect(asked).toEqual([["m9", "m8", "m7", "m6", "m5", "m4", "m3", "m2"], ["m1", "m0"]]);
    expect(queryDashboardBatch.mock.calls[0][4].fresh).toBe(false);
  });

  it("draws what a widget showed the last time while it is read again", async () => {
    const seen = { columns: ["n"], rows: [[1]], row_count: 1 };
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), id: "again", widgets: [CHART] });
    queryDashboardBatch.mockResolvedValue({ results: { w2: seen } });
    await open();
    await act(() => ctx.refreshWidget("w2"));
    await act(() => ctx.loadDashboard("again"));
    let arrived;
    queryDashboardBatch.mockReturnValue(new Promise((done) => (arrived = done)));
    let asked;
    act(() => void (asked = ctx.refreshWidget("w2")));
    await act(async () => {});
    expect(ctx.widgetData.w2).toMatchObject({ rows: [[1]], loading: true });
    await act(async () => { arrived({ results: { w2: { ...seen, rows: [[2]] } } }); await asked; });
    expect(ctx.widgetData.w2).toMatchObject({ rows: [[2]], loading: false });
  });

  it("reads the warehouse again when somebody asks for it", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART] });
    await open();
    await act(() => ctx.refreshWidget("w2", { fresh: true }));
    expect(queryDashboardBatch.mock.calls[0][4]).toEqual({ widgets: ["w2"], fresh: true });
  });

  it("asks for all of them when the dashboard on the screen is read again", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART] });
    await open();
    await later();
    await act(() => ctx.loadDashboard("d1"));
    await later();
    expect(queryDashboardBatch).toHaveBeenCalledTimes(1);
  });
});

describe("undo", () => {
  it("is kept by the server: a step brings back the dashboard as it was, and reads again what shows something else", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART, { ...CHART, id: "w3" }], steps: { undo: 0, redo: 0 } });
    updateWidget.mockResolvedValue({ ...CHART, title: "After", sql_query: "SELECT 2", steps: { undo: 1, redo: 0, undo_what: "A change to After" } });
    await open();
    expect(ctx.canUndo).toBe(false);
    await act(() => ctx.updateWidget("w2", { title: "After", sql_query: "SELECT 2" }));
    expect([ctx.canUndo, ctx.undoWhat]).toEqual([true, "A change to After"]);

    stepDashboard.mockResolvedValue({ said: "Undone: a change", steps: {}, dashboard: { ...structuredClone(DASH), widgets: [CHART, { ...CHART, id: "w3", position: { x: 9, y: 1, w: 6, h: 4 } }], steps: { undo: 0, redo: 1 } } });
    await act(() => ctx.undo());
    expect(stepDashboard).toHaveBeenCalledWith("d1", "undo", false);
    expect([ctx.dashboard.widgets[0].title, ctx.canUndo, ctx.canRedo]).toEqual(["Sales", false, true]);
    expect(queryDashboardBatch.mock.calls.map((c) => c[4].widgets)).toEqual([["w2"]]);
    expect(screen.getByRole("status")).toHaveTextContent("Undone: a change");
  });

  it("says what was changed elsewhere before it is taken back, and does it at the next press", async () => {
    await open();
    const now = { ...structuredClone(DASH), steps: { undo: 1, redo: 0 } };
    stepDashboard.mockResolvedValue({ ask: "Made in the simple view by Kari: Sales was moved.", steps: {}, dashboard: now });
    await act(() => ctx.undo());
    expect(screen.getByRole("status")).toHaveTextContent("Made in the simple view by Kari");
    stepDashboard.mockResolvedValue({ said: "Undone", steps: {}, dashboard: now });
    await act(() => ctx.undo());
    expect(stepDashboard.mock.calls.map((c) => c[2])).toEqual([false, true]);
    // The question is for that one alone, and gone when something else is done.
    stepDashboard.mockResolvedValue({ ask: "Again", steps: {}, dashboard: now });
    await act(() => ctx.undo());
    await act(() => ctx.saveDashboard({ name: "New" }));
    await act(() => ctx.undo());
    expect(stepDashboard.mock.calls.map((c) => c[2])).toEqual([false, true, false, false]);
  });

  it("sends changes one after another", async () => {
    await open();
    let first;
    updateDashboard.mockReturnValueOnce(new Promise((done) => (first = done)));
    let both;
    act(() => { both = Promise.all([ctx.saveDashboard({ name: "One" }), ctx.saveDashboard({ name: "Two" })]); });
    await act(async () => {});
    expect(updateDashboard.mock.calls.map((c) => c[1].name)).toEqual(["One"]);
    expect(ctx.saving).toBe(true);
    await act(async () => { first({}); await both; });
    expect(updateDashboard.mock.calls.map((c) => c[1].name)).toEqual(["One", "Two"]);
    expect([ctx.saving, ctx.dashboard.name]).toEqual([false, "Two"]);
  });

  it("sends only the settings that changed, so that what the other view has there stays", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), settings: { darkMode: true, simple: true, front: "x" } });
    await open();
    await act(() => ctx.saveDashboard({ settings: { ...ctx.dashboard.settings, darkMode: undefined, theme: { background: "#ffffff" } } }));
    expect(updateDashboard.mock.calls[0]).toEqual(["d1", { settings_changes: { darkMode: null, theme: { background: "#ffffff" } } }]);
    await act(() => ctx.saveView("Q3"));
    expect(Object.keys(updateDashboard.mock.calls[1][1].settings_changes)).toEqual(["saved_views"]);
  });

  it("changes several widgets in one step", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [CHART, { ...CHART, id: "w3" }] });
    const config = { bgColor: "#000" };
    updateWidgets.mockResolvedValue({ widgets: [{ id: "w2", config }, { id: "w3", config }], steps: { undo: 1, redo: 0 } });
    await open();
    await act(() => ctx.updateWidgets([{ id: "w2", updates: { config } }, { id: "w3", updates: { config } }]));
    expect(updateWidgets).toHaveBeenCalledTimes(1);
    expect(ctx.dashboard.widgets.map((w) => w.config)).toEqual([config, config]);
  });

  it("puts the others where the server has moved them when one is deleted", async () => {
    getDashboard.mockResolvedValue({ ...structuredClone(DASH), widgets: [...structuredClone(DASH.widgets), CHART] });
    deleteWidget.mockResolvedValue({ places: { w2: { x: 1, y: 1, w: 6, h: 4 } }, steps: { undo: 1, redo: 0 } });
    await open();
    await act(() => ctx.removeWidget("w1"));
    expect(ctx.dashboard.widgets.map((w) => [w.id, w.position.y])).toEqual([["w2", 1]]);
  });

  it("reports an undo that cannot be saved", async () => {
    await open();
    stepDashboard.mockRejectedValueOnce(new Error("Error (500): locked"));
    await act(() => ctx.undo());
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't undo: Error (500): locked");
  });
});

describe("failed writes", () => {
  it("reports a failed widget update and resolves null", async () => {
    await open();
    updateWidget.mockRejectedValueOnce(new Error("Error (403): not allowed"));

    let result;
    await act(async () => { result = await ctx.updateWidget("w1", { title: "x" }); });

    expect(result).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save the widget: Error (403): not allowed");
    expect(ctx.canUndo).toBe(false);
  });

  it("rolls back a saved view the server refused", async () => {
    await open();
    updateDashboard.mockRejectedValueOnce(new Error("boom"));

    await act(() => ctx.saveView("Mine"));

    expect(ctx.savedViews).toEqual([]);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save the view: boom");
  });

  it("resolves false from a failed dashboard save and leaves nothing to undo", async () => {
    await open();
    updateDashboard.mockRejectedValueOnce(new Error("boom"));

    let ok;
    await act(async () => { ok = await ctx.saveDashboard({ name: "Nope" }); });

    expect(ok).toBe(false);
    expect(ctx.dashboard.name).toBe("Sales");
    expect(ctx.canUndo).toBe(false);
  });
});

it("says dates chosen in the simple view in words", () => {
  expect(["2025", "2026-Q1", "2026-05", "2026-01-03_2026-02-09"].map(datesOf)).toEqual(["2025", "Q1 2026", "May 2026", "3 Jan 2026 to 9 Feb 2026"]);
});
