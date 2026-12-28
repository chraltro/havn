import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act, waitFor, within } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getAutocomplete: vi.fn(() => Promise.resolve({ columns: [] })),
  },
}));
vi.mock("./ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));
// Whether the project has the simple view on; the server is not asked here.
let simpleView = false;
vi.mock("./shell/SimpleViewLink", async (original) => ({ ...(await original()), useSimpleViewEnabled: (ask = true) => ask && simpleView }));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardCanvas } = await import("./DashboardCanvas");

// The canvas picks its column count from the grid's measured width.
let gridWidth = 1400;
class FakeResizeObserver {
  constructor(cb) { this.cb = cb; }
  observe() { this.cb([{ contentRect: { width: gridWidth } }]); }
  disconnect() {}
}

const PAGES = [{ id: "p1", name: "Main" }, { id: "p2", name: "Ops" }];

let ctx;
function makeCtx(dashboard) {
  return {
    dashboard,
    editMode: true,
    setEditMode: vi.fn(),
    saveDashboard: vi.fn(() => Promise.resolve(true)),
    refreshAll: vi.fn(),
    addWidget: vi.fn(),
    removeWidget: vi.fn(),
    updateWidget: vi.fn(),
    updatePositions: vi.fn(),
    autoRefresh: 0,
    setAutoRefresh: vi.fn(),
    undo: vi.fn(),
    redo: vi.fn(),
    canUndo: false,
    canRedo: false,
    saving: false,
    lastSavedAt: null,
    widgetData: {},
    refreshWidget: vi.fn(),
    setCrossFilter: vi.fn(),
    showToast: vi.fn(),
  };
}

function renderCanvas(props = {}) {
  return render(
    <DashboardContext.Provider value={ctx}>
      <DashboardCanvas onBack={() => {}} onEditWidget={() => {}} {...props} />
    </DashboardContext.Provider>,
  );
}

beforeEach(() => {
  gridWidth = 1400;
  simpleView = false;
  globalThis.ResizeObserver = FakeResizeObserver;
  ctx = makeCtx({
    id: "d1", name: "Sales", description: "", filters: [], settings: { pages: PAGES },
    widgets: [
      { id: "w1", widget_type: "text", title: "Ops note", config: { page_id: "p2", content: "a" }, position: { x: 1, y: 1, w: 6, h: 3 } },
      { id: "w2", widget_type: "text", title: "Ops todo", config: { page_id: "p2", content: "b" }, position: { x: 7, y: 1, w: 6, h: 3 } },
    ],
  });
});

afterEach(() => {
  delete globalThis.ResizeObserver;
  vi.restoreAllMocks();
});

describe("DashboardCanvas", () => {
  it("keeps what is used now and then in one menu, and closes it on Escape", () => {
    renderCanvas();
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const names = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(names).toEqual(["Refresh now", "Filters", "Settings", "Share", "Fullscreen"]);
    expect(screen.getByRole("menuitemradio", { name: "Off" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("menuitemradio", { name: "5m" }));
    expect(ctx.setAutoRefresh).toHaveBeenCalledWith(300);
    expect(screen.queryByRole("menu")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(ctx.setEditMode).not.toHaveBeenCalled();
  });

  it("says who edited the dashboard last on its name, and that changes are saved as they are made", () => {
    ctx.dashboard.updated_by = "kari";
    renderCanvas();
    expect(screen.getByText("Saved")).toHaveAttribute("title", "Changes are saved as you make them");
    expect(screen.getByRole("heading", { level: 2 })).toHaveAttribute("title", expect.stringContaining("edited by kari"));
    expect(screen.queryByText(/Edited by/)).toBeNull();
  });

  it("lets the name be cleared and typed anew in the settings, and saves only what changed", async () => {
    renderCanvas();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    const name = screen.getByRole("textbox", { name: "Name" });
    const was = name.value;
    fireEvent.change(name, { target: { value: "" } });
    expect(name).toHaveValue("");
    fireEvent.blur(name);
    expect(name).toHaveValue(was);
    fireEvent.blur(screen.getByRole("textbox", { name: "Description" }));
    expect(ctx.saveDashboard).not.toHaveBeenCalled();
    fireEvent.change(name, { target: { value: " Orders " } });
    fireEvent.blur(name);
    expect(ctx.saveDashboard).toHaveBeenCalledTimes(1);
    expect(ctx.saveDashboard).toHaveBeenCalledWith({ name: "Orders" });
  });

  it("closes the settings dialog on Escape without leaving edit mode", async () => {
    renderCanvas();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    const dialog = screen.getByRole("dialog", { name: "Dashboard Settings" });

    // Focus elsewhere: the canvas shortcut must still stand down while a modal is open.
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(ctx.setEditMode).not.toHaveBeenCalled();

    fireEvent.keyDown(within(dialog).getByRole("button", { name: "Close" }), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(ctx.setEditMode).not.toHaveBeenCalled();
    await act(async () => {}); // the settings panel's column lookup
  });

  it("asks before deleting a page and says its widgets will be hidden", async () => {
    const showConfirm = vi.fn(() => Promise.resolve(false));
    renderCanvas({ showConfirm });

    fireEvent.contextMenu(screen.getByRole("button", { name: "Ops" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(showConfirm).toHaveBeenCalled());
    expect(showConfirm.mock.calls[0][1]).toMatch(/2 widgets will no longer be shown on any page/);
    expect(ctx.saveDashboard).not.toHaveBeenCalled();

    showConfirm.mockResolvedValueOnce(true);
    fireEvent.contextMenu(screen.getByRole("button", { name: "Ops" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(ctx.saveDashboard).toHaveBeenCalledWith({ settings: { pages: [PAGES[0]] } }));
  });

  it("brings a widget that was added into view, and not the ones of a page that is opened", async () => {
    const seen = vi.fn();
    Element.prototype.scrollIntoView = function () { seen(this.dataset.widgetId); };
    const all = ctx.dashboard.widgets;
    const show = () => (
      <DashboardContext.Provider value={ctx}>
        <DashboardCanvas onBack={() => {}} onEditWidget={() => {}} />
      </DashboardContext.Provider>
    );
    ctx = { ...ctx, dashboard: { ...ctx.dashboard, widgets: all.slice(0, 1) } };
    const view = render(show());
    fireEvent.click(screen.getByRole("button", { name: "Ops" }));
    expect(seen).not.toHaveBeenCalled();
    ctx = { ...ctx, dashboard: { ...ctx.dashboard, widgets: all } };
    view.rerender(show());
    expect(seen.mock.calls).toEqual([["w2"]]);
    delete Element.prototype.scrollIntoView;
  });

  it("stacks narrow widgets across their full height in grid rows", () => {
    gridWidth = 500;
    ctx.dashboard.settings = {};
    ctx.dashboard.widgets = [
      { id: "w1", widget_type: "text", title: "Tall", config: { content: "a" }, position: { x: 1, y: 1, w: 12, h: 5 } },
      { id: "w2", widget_type: "text", title: "Next", config: { content: "b" }, position: { x: 13, y: 1, w: 12, h: 3 } },
    ];
    renderCanvas();

    const cell = (title) => screen.getByTitle(title).closest('[style*="grid-column"]');
    expect(cell("Tall").style.gridRow).toBe("span 5");
    expect(cell("Tall").style.minHeight).toBe("0px");
    expect(cell("Next").style.gridRow).toBe("span 3");
  });

  describe("on a laptop, with the file tree beside it", () => {
    const press = (el, type, x, y) => fireEvent(el, new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y }));

    beforeEach(() => {
      gridWidth = 940;
      ctx.dashboard.settings = {};
      ctx.dashboard.widgets = [
        { id: "w1", widget_type: "text", title: "Wide", config: { content: "a" }, position: { x: 1, y: 1, w: 16, h: 5 } },
        { id: "w2", widget_type: "text", title: "Beside", config: { content: "b" }, position: { x: 17, y: 1, w: 8, h: 5 } },
      ];
      vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(24 * 40 - 12 + 32);
    });

    const cell = (title) => screen.getByTitle(title).closest('[style*="grid-column"]');

    it("keeps its 24 columns, and lets no widget cover another", async () => {
      let saved;
      ctx.updatePositions.mockReturnValue(new Promise((done) => { saved = done; }));
      renderCanvas();
      expect(cell("Wide").parentElement.style.gridTemplateColumns).toBe("repeat(24, minmax(0, 1fr))");

      press(screen.getAllByTitle("Drag to move")[0], "pointerdown", 100, 100);
      press(document, "pointermove", 100 + 8 * 40, 110);
      expect(cell("Wide").style.gridColumn).toBe("9 / span 16");
      expect(cell("Beside").style.gridColumn).toBe("1 / span 8");
      press(document, "pointerup", 100 + 8 * 40, 110);
      expect(ctx.updatePositions).toHaveBeenCalledWith([
        { id: "w1", position: { x: 9, y: 1, w: 16, h: 5 } },
        { id: "w2", position: { x: 1, y: 1, w: 8, h: 5 } },
      ]);
      // Where it was dropped, and not back where it came from, until the save is through.
      expect(cell("Wide").style.gridColumn).toBe("9 / span 16");
      await act(async () => saved(true));
    });

    it("puts it back on Escape, without leaving edit mode", () => {
      renderCanvas();
      press(screen.getAllByTitle("Drag to resize")[0], "pointerdown", 600, 300);
      press(document, "pointermove", 600, 300 + 2 * 76);
      expect(cell("Wide").style.gridRow).toBe("1 / span 7");
      fireEvent.keyDown(document.body, { key: "Escape" });
      press(document, "pointerup", 600, 452);
      expect(cell("Wide").style.gridRow).toBe("1 / span 5");
      expect(ctx.updatePositions).not.toHaveBeenCalled();
      expect(ctx.setEditMode).not.toHaveBeenCalled();
    });
  });

  it("links to the dashboard in the simple view where the project has it on", () => {
    localStorage.removeItem("havn_view");
    const { unmount } = renderCanvas();
    expect(screen.queryByRole("link", { name: "Show in simple view" })).toBeNull();
    unmount();

    simpleView = true;
    renderCanvas();
    const link = screen.getByRole("link", { name: "Show in simple view" });
    expect(link.getAttribute("href")).toBe("/simple/d/d1");
    link.addEventListener("click", (e) => e.preventDefault());
    fireEvent.click(link);
    // "/" opens the view that was chosen last.
    expect(localStorage.getItem("havn_view")).toBe("simple");
  });

  it("has no way to the simple view for a template or an embedded dashboard", () => {
    simpleView = true;
    ctx.dashboard.is_template = true;
    const { unmount } = renderCanvas();
    expect(screen.queryByRole("link", { name: "Show in simple view" })).toBeNull();
    unmount();
    ctx.dashboard.is_template = false;
    renderCanvas({ embedMode: true });
    expect(screen.queryByRole("link", { name: "Show in simple view" })).toBeNull();
  });

  const openSettings = async () => {
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Settings" }));
    await act(async () => {}); // the settings panel's column lookup
  };

  it("shows the dashboard to people who only have the simple view when that is switched on", async () => {
    simpleView = true;
    const { unmount } = renderCanvas();
    await openSettings();
    const box = screen.getByRole("checkbox", { name: "Show to people who only have the simple view" });
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    expect(ctx.saveDashboard).toHaveBeenCalledWith({ settings: { pages: PAGES, show_in_simple: true } });
    unmount();

    ctx.dashboard.settings = { pages: PAGES, show_in_simple: true };
    renderCanvas();
    await openSettings();
    const on = screen.getByRole("checkbox", { name: "Show to people who only have the simple view" });
    expect(on.checked).toBe(true);
    fireEvent.click(on);
    expect(ctx.saveDashboard).toHaveBeenLastCalledWith({ settings: { pages: PAGES, show_in_simple: undefined } });
  });

  it("leaves that switch out where the project has no simple view", async () => {
    renderCanvas();
    await openSettings();
    expect(screen.queryByRole("checkbox", { name: "Show to people who only have the simple view" })).toBeNull();
  });

  it("keeps an embedded canvas in the page flow instead of pinning it over the filter bar", () => {
    const { container } = renderCanvas({ embedMode: true });
    expect(container.firstChild.style.position).toBe("");
    expect(container.firstChild.style.flex).toMatch(/^1/);
  });
});
