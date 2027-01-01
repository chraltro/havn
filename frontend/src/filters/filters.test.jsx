import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { asChosen, filtersInAddress, openedWith, withFilters } from "../filterAddress";
import { BrandContext } from "../charts/brand";
import { withFilter } from "../simple/parts/FilterStrip";
import Slicer from "./Slicer";
import { filterOf, inStrip } from "./onPage";
import { relativeDates, shownAs, valueText } from "./words";

vi.mock("../api", async (real) => ({ ...(await real()), api: { getAutocomplete: vi.fn(() => Promise.resolve({ columns: [] })), getStandingStill: vi.fn(() => Promise.resolve({ reads: [] })), runQuery: vi.fn(() => Promise.resolve({ rows: [["North"], ["South"], [null]] })) } }));
const { default: DashboardContext } = await import("../DashboardContext");
const { default: DashboardFilterManager } = await import("../DashboardFilterManager");

const REGION = { id: "f1", label: "Region", type: "dropdown", column: "region" };
const names = { options: ["North", "South", "West"] };

async function draw(filter, value, got = names, more = {}) {
  const set = vi.fn();
  const view = render(<Slicer filter={filter} value={value} set={set} load={() => Promise.resolve(got)} locale="en" {...more} />);
  await act(async () => {});
  return { set, ...view };
}

describe("a filter on the page", () => {
  it("is buttons where one is pressed and pressed again lets go", async () => {
    const { set } = await draw({ ...REGION, shown: "buttons" }, "South");
    const group = screen.getByRole("group", { name: "Region" });
    expect(within(group).getAllByRole("button", { pressed: true }).map((b) => b.textContent)).toEqual(["South"]);
    fireEvent.click(screen.getByRole("button", { name: "North" }));
    expect(set).toHaveBeenLastCalledWith("North");
    fireEvent.click(screen.getByRole("button", { name: "South" }));
    expect(set).toHaveBeenLastCalledWith(null);
  });

  it("is an open list where several can be chosen, and is searched when it is long", async () => {
    const many = { options: Array.from({ length: 12 }, (_, i) => `Shop ${i + 1}`) };
    const { set } = await draw({ ...REGION, type: "multi_select", shown: "list" }, ["Shop 2"], many);
    fireEvent.click(screen.getByRole("checkbox", { name: "Shop 3" }));
    expect(set).toHaveBeenLastCalledWith(["Shop 2", "Shop 3"]);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "12" } });
    expect(screen.getAllByRole("checkbox").map((b) => b.closest("label").textContent)).toEqual(["All", "Shop 12"]);
  });

  it("is a button that opens the names where several can be chosen from a menu", async () => {
    const { set } = await draw({ ...REGION, type: "multi_select", shown: "menu" }, ["\u2205", "South"]);
    const button = screen.getByRole("button", { name: "Region: empty, South" });
    expect(document.getElementById(button.getAttribute("popovertarget"))).toHaveAttribute("popover", "auto");
    fireEvent.click(screen.getByRole("checkbox", { name: "West", hidden: true }));
    expect(set).toHaveBeenLastCalledWith(["\u2205", "South", "West"]);
  });

  it("calls the rows without a value empty, and finds them by that word", async () => {
    const { set } = await draw({ ...REGION, type: "multi_select", shown: "list" }, null, { options: [...Array.from({ length: 12 }, (_, i) => `Shop ${i + 1}`), "\u2205"] });
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "emp" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "empty" }));
    expect(set).toHaveBeenLastCalledWith(["\u2205"]);
    expect(valueText("nb", ["\u2205", "Shop 1"])).toBe("tom, Shop 1");
  });

  it("keeps what is chosen in sight when the data has no such value", async () => {
    await draw({ ...REGION, shown: "buttons" }, "Gone");
    expect(screen.getByRole("button", { name: "Gone", pressed: true })).toBeInTheDocument();
  });

  it("is a slider with two handles, and the page follows when one is let go", async () => {
    const { set } = await draw({ ...REGION, type: "number_range", shown: "slider" }, null, { options: [], low: 0, high: 100 });
    const [from, to] = screen.getAllByRole("slider");
    fireEvent.change(from, { target: { value: "20" } });
    expect(set).not.toHaveBeenCalled();
    fireEvent.pointerUp(from);
    expect(set).toHaveBeenLastCalledWith({ min: 20, max: null });
    // They do not pass each other.
    fireEvent.change(to, { target: { value: "5" } });
    fireEvent.pointerUp(to);
    expect(set).toHaveBeenLastCalledWith({ min: 20, max: 20 });
  });

  it("goes month by month where the data does, and takes the whole of the last one", async () => {
    const { set } = await draw({ ...REGION, type: "date_range", shown: "slider" }, null, { options: [], low: "2025-12-01", high: "2026-12-01" });
    const [from, to] = screen.getAllByRole("slider");
    expect(from).toHaveAttribute("aria-valuetext", "December 2025");
    fireEvent.change(from, { target: { value: String(Number(from.min) + 3) } });
    fireEvent.change(to, { target: { value: String(Number(from.min) + 14 - 4) } });
    fireEvent.pointerUp(to);
    expect(set).toHaveBeenLastCalledWith({ from: "2026-03-01", to: "2026-10-31" });
  });

  afterEach(() => { vi.useRealTimers(); });

  it("has the periods that move with the days as buttons", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 10, 20) });
    const { set } = await draw({ ...REGION, type: "date_range", shown: "buttons" }, relativeDates("this_year"));
    expect(screen.getByRole("button", { name: "This year", pressed: true })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "This quarter" }));
    expect(set).toHaveBeenLastCalledWith(relativeDates("this_quarter"));
    expect(relativeDates("this_quarter", new Date(2026, 10, 20))).toEqual({ from: "2026-10-01", to: "2026-11-20" });
  });

  it("marks the period that was pressed in January, when three of them are the same days", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2027, 0, 14) });
    await draw({ ...REGION, type: "date_range", shown: "buttons" }, relativeDates("this_year"));
    for (const name of ["This year", "This quarter", "This month"]) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(screen.getAllByRole("button", { pressed: true }).map((b) => b.textContent)).toEqual([name]);
    }
  });

  it("says what is chosen where nothing can be pressed, and not a name the reader may not see", async () => {
    const { container, rerender } = render(<Slicer filter={REGION} value={["North", "West"]} locale="nb" />);
    expect(container).toHaveTextContent("RegionNorth, West");
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<Slicer filter={REGION} value={null} unseen locale="nb" />);
    expect(container).toHaveTextContent("RegionSkjult for deg");
  });

  it("is in the first colour of the look", async () => {
    const { container } = render(<BrandContext.Provider value={{ palette: ["#112233"] }}><Slicer filter={REGION} value={null} locale="en" /></BrandContext.Provider>);
    expect(container.firstChild.style.getPropertyValue("--hv-chosen")).toBe("#112233");
    expect(container.firstChild.style.getPropertyValue("--hv-on-chosen")).toBe("#fff");
  });

  it("is only drawn in a way its type can be", () => {
    expect([shownAs({ ...REGION, shown: "slider" }), shownAs({ ...REGION, shown: "list" }), shownAs({ ...REGION, type: "text", shown: "list" })]).toEqual(["menu", "list", "menu"]);
  });

  it("writes a range in words", () => {
    expect(valueText("nb", { from: "2026-01-01", to: "2026-03-31" })).toBe("1. jan. 2026 til 31. mars 2026");
    expect(valueText("en", { min: 1200, max: null })).toBe("From 1,200");
    expect(valueText("en", null)).toBe("All");
  });
});

describe("where a filter stands", () => {
  it("is in the strip until a widget draws it", () => {
    const other = { ...REGION, id: "f2" };
    const widget = { widget_type: "filter", config: { filter: "f1" } };
    expect(inStrip([REGION, other], [widget])).toEqual([other]);
    expect(filterOf(widget, [REGION])).toBe(REGION);
    expect(filterOf({ widget_type: "text", config: { filter: "f1" } }, [REGION])).toBeUndefined();
  });
});

describe("a value it starts with", () => {
  beforeEach(() => window.history.replaceState(null, "", "/x"));

  it("stands until the address or somebody says otherwise", () => {
    const starts = { region: "North", secret: null };
    expect(openedWith(starts)).toEqual({ region: "North" });
    window.history.replaceState(null, "", withFilters("/x", asChosen({ shop: "Oslo" }, starts)));
    expect(filtersInAddress()).toEqual({ region: "", secret: "", shop: "Oslo" });
    expect(openedWith(starts)).toEqual({ shop: "Oslo" });
  });

  it("is emptied, and not put back, by whoever wants everything", () => {
    const picked = { filters: {}, clicks: [], parameters: {} };
    expect(withFilter({ starts: { region: "North" } }, picked, "region", null).filters).toEqual({ region: "" });
    expect(withFilter({ starts: {} }, { ...picked, filters: { region: "North" } }, "region", null).filters).toEqual({});
  });
});

describe("the filter's own settings", () => {
  const widgets = [
    { id: "w1", widget_type: "chart", title: "Sales", sql_query: "SELECT 1", config: { ignores: { filters: ["region"] } } },
    { id: "w2", widget_type: "chart", title: "Costs", sql_query: "SELECT 1", config: {} },
    { id: "w3", widget_type: "text", title: "Note", config: {} },
  ];

  it("sends its look, its place, its start and who follows it", async () => {
    const saveDashboard = vi.fn(() => Promise.resolve(true));
    const pages = [{ id: "a", name: "Sales" }, { id: "b", name: "Costs" }];
    const filters = [{ ...REGION, options_sql: "SELECT DISTINCT region FROM t" }];
    render(
      <DashboardContext.Provider value={{ dashboard: { id: "d", filters, widgets, settings: { pages } }, saveDashboard }}>
        <DashboardFilterManager onClose={() => {}} pageId="a" />
      </DashboardContext.Provider>,
    );
    await act(async () => {});
    expect(screen.getByText("Which figures follow: 1 of 2")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Shown as"), { target: { value: "buttons" } });
    fireEvent.change(screen.getByLabelText("Where it stands"), { target: { value: "b" } });
    expect(within(screen.getByRole("combobox", { name: "Starts with" })).getByRole("option", { name: "empty" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Starts with" }), { target: { value: "South" } });
    fireEvent.click(screen.getByLabelText("Sales"));
    fireEvent.click(screen.getByLabelText("Costs"));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save filters" })));
    expect(saveDashboard).toHaveBeenCalledWith({ filters: [{ ...filters[0], shown: "buttons", place: "page", page_id: "b", start: "South", ignored_by: ["w2"] }] });
  });
});
