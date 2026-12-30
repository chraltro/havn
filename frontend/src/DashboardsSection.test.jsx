import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import React from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

const getDashboard = vi.fn();
vi.mock("./api", async (real) => ({
  ...(await real()), api: { getDashboard: (...a) => getDashboard(...a) } }));
vi.mock("./DashboardListPanel", () => ({
  default: ({ onOpenDashboard }) => <button onClick={() => onOpenDashboard("d2")}>the list</button>,
}));
vi.mock("./DashboardFilterBar", () => ({ default: () => null }));
vi.mock("./DashboardCanvas", async () => {
  const { useDashboard } = await import("./DashboardContext");
  return {
    default: ({ onBack, onEditWidget }) => {
      const { dashboard, editMode } = useDashboard();
      return (
        <div>
          <h2>{dashboard.name}</h2>
          <span>{editMode ? "editing" : "reading"}</span>
          <button onClick={onBack}>back</button>
          <button onClick={() => onEditWidget(dashboard.widgets[0])}>edit first</button>
          <button onClick={() => onEditWidget({ widget_type: "chart" })}>add one</button>
        </div>
      );
    },
  };
});
vi.mock("./WidgetEditor", () => ({
  default: ({ widget, onClose }) => (
    <div role="dialog">
      editor of {widget.id || "a new widget"}
      <button onClick={onClose}>close editor</button>
    </div>
  ),
}));

const { default: DashboardsPage } = await import("./DashboardsSection");

const BOARDS = {
  d1: { id: "d1", name: "Sales", settings: {}, widgets: [{ id: "w1", widget_type: "text" }, { id: "w2", widget_type: "text" }] },
  d2: { id: "d2", name: "Costs", settings: {}, widgets: [{ id: "w9", widget_type: "text" }] },
};
const at = () => window.location.pathname + window.location.search;
const go = (path) => window.history.replaceState(null, "", path);
const travel = async (path) => {
  go(path);
  await act(async () => { window.dispatchEvent(new PopStateEvent("popstate")); });
};

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  getDashboard.mockReset().mockImplementation((id) => (BOARDS[id] ? Promise.resolve(structuredClone(BOARDS[id])) : Promise.reject(new Error("Dashboard not found"))));
});
afterEach(() => {
  vi.restoreAllMocks();
  go("/");
});

describe("the dashboard in the address", () => {
  it("shows the list on the plain path", async () => {
    go("/data/dashboards");
    render(<DashboardsPage />);
    expect(await screen.findByText("the list")).toBeTruthy();
    expect(getDashboard).not.toHaveBeenCalled();
  });

  it("opens the dashboard the path names, as after a reload", async () => {
    go("/data/dashboards/d1");
    render(<DashboardsPage />);
    expect(await screen.findByRole("heading", { name: "Sales" })).toBeTruthy();
    expect(screen.getByText("reading")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(at()).toBe("/data/dashboards/d1");
  });

  it("opens the editor of the widget the address names", async () => {
    go("/data/dashboards/d1?widget=w2");
    render(<DashboardsPage />);
    expect(await screen.findByText("editor of w2")).toBeTruthy();
    expect(at()).toBe("/data/dashboards/d1?widget=w2");
    fireEvent.click(screen.getByText("close editor"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(at()).toBe("/data/dashboards/d1");
  });

  it("drops a widget the dashboard does not have from the address", async () => {
    go("/data/dashboards/d1?widget=gone&f_region=%22north%22");
    render(<DashboardsPage />);
    await screen.findByRole("heading", { name: "Sales" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(at()).toBe("/data/dashboards/d1?f_region=%22north%22");
  });

  it("opens ready to be changed when asked to, once", async () => {
    go("/data/dashboards/d1?edit=1");
    render(<DashboardsPage />);
    expect(await screen.findByText("editing")).toBeTruthy();
    expect(at()).toBe("/data/dashboards/d1");
  });

  it("returns to the list when the dashboard is gone", async () => {
    go("/data/dashboards/nope");
    render(<DashboardsPage />);
    expect(await screen.findByText("the list")).toBeTruthy();
    expect(at()).toBe("/data/dashboards");
  });

  it("puts a dashboard opened from the list in the address, and takes it out when it is closed", async () => {
    go("/data/dashboards");
    const steps = window.history.length;
    render(<DashboardsPage />);
    fireEvent.click(await screen.findByText("the list"));
    expect(await screen.findByRole("heading", { name: "Costs" })).toBeTruthy();
    expect(at()).toBe("/data/dashboards/d2");
    expect(window.history.length).toBe(steps + 1);
    fireEvent.click(screen.getByText("back"));
    expect(await screen.findByText("the list")).toBeTruthy();
    expect(at()).toBe("/data/dashboards");
  });

  it("names the widget being edited in the address, and not one that is not saved yet", async () => {
    go("/data/dashboards/d1");
    render(<DashboardsPage />);
    fireEvent.click(await screen.findByText("edit first"));
    expect(screen.getByText("editor of w1")).toBeTruthy();
    expect(at()).toBe("/data/dashboards/d1?widget=w1");
    fireEvent.click(screen.getByText("add one"));
    expect(screen.getByText("editor of a new widget")).toBeTruthy();
    expect(at()).toBe("/data/dashboards/d1");
  });

  it("follows back and forward", async () => {
    go("/data/dashboards/d1");
    render(<DashboardsPage />);
    await screen.findByRole("heading", { name: "Sales" });
    await travel("/data/dashboards");
    expect(await screen.findByText("the list")).toBeTruthy();
    await travel("/data/dashboards/d2?widget=w9");
    expect(await screen.findByRole("heading", { name: "Costs" })).toBeTruthy();
    expect(screen.getByText("editor of w9")).toBeTruthy();
    await travel("/data/dashboards/d2");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(getDashboard).toHaveBeenCalledTimes(2);
  });

  it("leaves the address alone when it is embedded", async () => {
    go("/#embed=true&dashboard=d1");
    render(<DashboardsPage embedMode />);
    expect(await screen.findByRole("heading", { name: "Sales" })).toBeTruthy();
    expect(window.location.pathname + window.location.hash).toBe("/#embed=true&dashboard=d1");
  });
});
