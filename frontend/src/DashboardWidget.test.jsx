import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

vi.mock("./api", () => ({ api: {} }));
vi.mock("./ChartPanel", () => ({ default: () => <div data-testid="chart" /> }));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: DashboardWidget } = await import("./DashboardWidget");

let ctx;
function renderWidget(widget) {
  return render(
    <DashboardContext.Provider value={ctx}>
      <DashboardWidget widget={widget} style={{ height: "100%" }} />
    </DashboardContext.Provider>,
  );
}

beforeEach(() => {
  ctx = {
    dashboard: { id: "d1" },
    editMode: true,
    widgetData: {},
    refreshWidget: vi.fn(),
    setCrossFilter: vi.fn(), crossFilters: [],
    updateWidget: vi.fn(),
    showToast: vi.fn(),
  };
});

describe("DashboardWidget", () => {
  it("closes fullscreen on Escape without the keypress reaching the canvas", () => {
    const canvasShortcut = vi.fn();
    document.addEventListener("keydown", canvasShortcut);
    try {
      renderWidget({ id: "w1", widget_type: "text", title: "Note", config: { content: "Hello" }, position: { h: 4 } });
      fireEvent.click(screen.getByTitle(/Expand to fullscreen/));
      expect(screen.getByRole("button", { name: "Close fullscreen" })).toBeInTheDocument();

      fireEvent.keyDown(document.body, { key: "Escape" });

      expect(screen.queryByRole("button", { name: "Close fullscreen" })).toBeNull();
      expect(canvasShortcut).not.toHaveBeenCalled();
    } finally {
      document.removeEventListener("keydown", canvasShortcut);
    }
  });

  it("lets a line of text stand on the page itself, and shows its box while it can be moved", () => {
    const note = (config) => ({ id: "n", widget_type: "text", title: "", config: { content: "Goals", ...config }, position: { h: 2 } });
    const box = (config) => renderWidget(note(config)).container.firstChild.style;
    expect(box({ plain: true }).border).toContain("1px solid");
    ctx.editMode = false;
    expect(box({}).border).toContain("1px solid");
    expect(box({ plain: true }).border).not.toContain("1px solid");
    expect(screen.getAllByText("Goals")).toHaveLength(3);
    expect(screen.queryAllByText("Note")).toHaveLength(1);
  });

  it("fetches the numbers of a saved answer, and goes by the answer's name", () => {
    const answer = { id: "a1", widget_type: "chart", chart_type: "bar", title: "", sql_query: null, source: "answer", source_ref: "revenue", config: {}, position: { h: 4 } };
    renderWidget(answer);
    expect(ctx.refreshWidget).toHaveBeenCalledWith("a1");
    expect(screen.queryByText(/No query configured/)).toBeNull();
    ctx.widgetData = { a1: { columns: ["month", "revenue"], rows: [["2026-10-01", 5]], row_count: 1, tile: { title: "Revenue per month" } } };
    renderWidget(answer);
    expect(screen.getByTitle("Revenue per month")).toBeInTheDocument();
  });

  it("says when it does not follow what the viewer has picked, with the filter's own name", () => {
    ctx.dashboard = { id: "d1", filters: [{ label: "Customer", column: "customer_name" }] };
    ctx.widgetData = { w: { columns: ["a"], rows: [[1]], row_count: 1, unfiltered: ["customer_name"] }, v: { columns: ["a"], rows: [[1]], row_count: 1, unfiltered: [] } };
    renderWidget({ id: "w", widget_type: "table", title: "Costs", sql_query: "SELECT 1", config: {}, position: { h: 4 } });
    expect(screen.getByText("Not filtered").title).toContain("Customer");
    renderWidget({ id: "v", widget_type: "table", title: "Sales", sql_query: "SELECT 1", config: {}, position: { h: 4 } });
    expect(screen.getAllByText("Not filtered")).toHaveLength(1);
    const said = screen.getByText("Not filtered").title;
    expect(screen.getAllByText(said)).toHaveLength(1);
    fireEvent.click(screen.getAllByTitle(/Expand to fullscreen/)[0]);
    expect(screen.getAllByText(said)).toHaveLength(2);
  });

  it("opens the settings on a double click on the numbers while the page is edited", () => {
    const onEdit = vi.fn();
    ctx.widgetData = { a1: { columns: ["n"], rows: [["five"]], row_count: 1 } };
    const widget = { id: "a1", widget_type: "table", title: "N", sql_query: "SELECT 5 AS n", config: {}, position: { h: 4 } };
    const show = () => render(<DashboardContext.Provider value={{ ...ctx }}><DashboardWidget widget={widget} onEdit={onEdit} style={{}} /></DashboardContext.Provider>);
    const { unmount } = show();
    fireEvent.doubleClick(screen.getByText("five"));
    expect(onEdit).toHaveBeenCalledWith(expect.objectContaining({ id: "a1" }));
    expect(ctx.setCrossFilter).not.toHaveBeenCalled();
    unmount();
    ctx.editMode = false;
    show();
    fireEvent.doubleClick(screen.getByText("five"));
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("lets someone who only reads take the numbers, and leaves the rest to edit mode", () => {
    ctx.editMode = false;
    ctx.widgetData = { a1: { columns: ["n"], rows: [[5]], row_count: 1 } };
    const widget = { id: "a1", widget_type: "table", title: "N", sql_query: "SELECT 5 AS n", config: {}, position: { h: 4 } };
    renderWidget(widget).unmount();
    renderWidget(widget);
    fireEvent.click(screen.getByTitle(/Widget menu/));
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
    for (const name of ["Edit", "Duplicate", "Lock", "Delete"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("closes the menu with Escape, and with a second press on its button", () => {
    ctx.widgetData = { a1: { columns: ["n"], rows: [[5]], row_count: 1 } };
    renderWidget({ id: "a1", widget_type: "table", title: "N", sql_query: "SELECT 5 AS n", config: {}, position: { h: 4 } });
    const button = screen.getByTitle(/Widget menu/);
    fireEvent.click(button);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    fireEvent.mouseDown(button);
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("says which dates a figure with no time axis is added up over", () => {
    const answer = { id: "a2", widget_type: "chart", chart_type: "hbar", title: "", sql_query: null, source: "answer", source_ref: "per-city", config: {}, position: { h: 4 } };
    const tile = { title: "Revenue per city", in_period: true, grain: null, from: "2025-12-01", to: "2026-12-01" };
    ctx.widgetData = { a2: { columns: ["city", "revenue"], rows: [["Molde", 5]], row_count: 1, tile } };
    const first = renderWidget(answer);
    expect(screen.getByText("December 2025 to November 2026")).toBeInTheDocument();
    first.unmount();
    // A chart along time shows its dates itself, and what stands as it is now has none.
    ctx.widgetData = { a2: { ...ctx.widgetData.a2, tile: { ...tile, grain: "month" } } };
    renderWidget(answer).unmount();
    expect(screen.queryByText(/ to 30 Nov/)).toBeNull();
    ctx.widgetData = { a2: { ...ctx.widgetData.a2, tile: { ...tile, in_period: false, from: null, to: null } } };
    renderWidget(answer);
    expect(screen.queryByText(/ to 30 Nov/)).toBeNull();
  });

  it("writes the dates of a single number under it, unless it has a line of its own there", () => {
    const figure = { id: "a3", widget_type: "kpi", title: "Revenue", sql_query: null, source: "answer", source_ref: "revenue", config: {}, position: { h: 4 } };
    ctx.widgetData = { a3: { columns: ["revenue"], rows: [[5]], row_count: 1, tile: { widget_type: "kpi", in_period: true, grain: null, from: "2025-12-01", to: "2026-12-01" } } };
    const first = renderWidget(figure);
    expect(screen.getByText("December 2025 to November 2026").closest(".hv-kpi")).toBeTruthy();
    first.unmount();
    renderWidget({ ...figure, config: { kpiSubtitle: "Before tax" } });
    expect(screen.getByText("Before tax").closest(".hv-kpi")).toBeTruthy();
    expect(screen.getByText("December 2025 to November 2026").closest(".hv-kpi")).toBeNull();
  });

  it("sorts and adds up every row of a table, and lets it own the only scroller", () => {
    const rows = Array.from({ length: 120 }, (_, i) => [i, 50, 1000 + i]);
    ctx.widgetData = { t1: { columns: ["n", "margin_pct", "account_no"], rows, row_count: rows.length } };
    const { container } = renderWidget({ id: "t1", widget_type: "table", title: "Numbers", sql_query: "SELECT n", config: { showSummary: true }, position: { h: 6 } });

    const header = screen.getByTitle(/^N: click to sort/);
    fireEvent.click(header);
    fireEvent.click(header);
    expect(container.querySelector("tbody td").textContent).toBe("119");
    // Percentages and account numbers do not add up to anything.
    expect([...container.querySelectorAll("tfoot td")].map((td) => td.textContent)).toEqual(["7,140", "", ""]);

    // A sticky header pins to its nearest scroller: there must be exactly one
    // between the table and the widget, the table's own.
    const scrollers = [];
    for (let el = container.querySelector("table").parentElement; el && el !== container; el = el.parentElement) {
      if (["auto", "scroll"].includes(el.style.overflow) || ["auto", "scroll"].includes(el.style.overflowY)) scrollers.push(el);
    }
    expect(scrollers).toHaveLength(1);
  });

  it("shows a reader the numbers of a table and no database types", () => {
    ctx.widgetData = { t1: { columns: ["invoice_month", "customer_name", "gross_margin_pct"], column_types: ["DATE", "VARCHAR", "DOUBLE"],
      rows: [["2026-03-01", "Fjord", 38.945151], ["2026-02-01", "Berg", null]], row_count: 2 } };
    renderWidget({ id: "t1", widget_type: "table", title: "Margin", sql_query: "SELECT 1", config: {}, position: { h: 6 } });
    expect(screen.queryByText(/VARCHAR|DATE|1\.2/)).toBeNull();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Invoice month", "Customer name", "Gross margin, %"]);
    expect(screen.getAllByRole("cell").map((td) => td.textContent)).toEqual(["March 2026", "Fjord", "38.95", "February 2026", "Berg", "–"]);

    // Its tools are behind one button, in the title bar.
    expect(screen.queryByRole("button", { name: "Filters" })).toBeNull();
    const tools = screen.getByRole("button", { name: "Columns, filters and long text" });
    fireEvent.click(tools);
    fireEvent.click(screen.getByRole("checkbox", { name: "Customer name" }));
    expect(screen.getAllByRole("columnheader")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Filter the rows" }));
    expect(screen.getByLabelText("Filter Invoice month")).toBeInTheDocument();
    fireEvent.click(tools);
    expect(screen.getByRole("button", { name: "Wrap long text" })).toBeInTheDocument();
  });
});
