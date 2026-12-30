import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";

const listDashboards = vi.fn();

// As one person has it: what is for several is tried where it is.
vi.mock("./parts", () => ({ together: {} }));
vi.mock("./api", () => ({
  api: {
    listDashboards: (...a) => listDashboards(...a),
    listDashboardTemplates: () => Promise.resolve([]),
  },
  request: () => Promise.resolve({ enabled: false }),
}));

// A viewer: the server refuses everything but reading.
let may = ["read"];
vi.mock("./AuthContext", () => ({ useCan: () => (permission) => may.includes(permission) }));
vi.mock("./shell/SimpleViewLink", async (original) => ({ ...(await original()), useSimpleViewEnabled: () => false }));

const { DashboardProvider } = await import("./DashboardContext");
const { default: DashboardListPanel } = await import("./DashboardListPanel");
const { default: NavRail } = await import("./NavRail");
const { SECTIONS } = await import("./navigation");

const SALES = { id: "d1", name: "Sales", description: "", widget_count: 2, updated_at: null };

async function renderDashboards() {
  await act(async () => {
    render(<DashboardProvider><DashboardListPanel onOpenDashboard={() => {}} /></DashboardProvider>);
  });
}

beforeEach(() => {
  may = ["read"];
  listDashboards.mockResolvedValue([SALES]);
});

describe("what somebody who can only read is offered", () => {
  it("has no agent in the rail", () => {
    render(<NavRail sections={SECTIONS} activeSection="Overview" onNavigate={() => {}} onToggleAgent={() => {}} />);
    expect(screen.queryByRole("button", { name: /^Agent/ })).toBeNull();
    expect(screen.getByRole("button", { name: /^Data/ })).toBeTruthy();
  });

  it("can open and export a dashboard, and is not offered to make, clone or delete one", async () => {
    await renderDashboards();
    expect(screen.queryByRole("button", { name: /New dashboard/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Actions for Sales|More actions|Sales/i, expanded: false }));
    expect(screen.getByRole("button", { name: "Export" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Clone" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("says that nobody has made a dashboard, without a button to make one", async () => {
    listDashboards.mockResolvedValue([]);
    await renderDashboards();
    expect(screen.getByText("Dashboards show up here once somebody has made one.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Create dashboard/ })).toBeNull();
  });
});

describe("what an editor is offered", () => {
  it("is everything", async () => {
    may = ["read", "write", "execute"];
    render(<NavRail sections={SECTIONS} activeSection="Overview" onNavigate={() => {}} onToggleAgent={() => {}} />);
    expect(screen.getByRole("button", { name: /^Agent/ })).toBeTruthy();
    await renderDashboards();
    expect(screen.getByRole("button", { name: /New dashboard/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import" })).toBeTruthy();
  });
});

describe("pages a role cannot use", () => {
  it("are left out of the sections, with the rest in order", async () => {
    const { sectionsFor, tabAllowed, SECTIONS } = await import("./navigation");
    const reads = (p) => p === "read";
    const shown = sectionsFor(reads);
    expect(shown.map((s) => s.id)).toEqual(["Overview", "Build", "Data", "Observe", "Configure"]);
    expect(shown.find((s) => s.id === "Build").tabs).toEqual(["Editor"]);
    expect(shown.find((s) => s.id === "Data").tabs).toEqual(["Query", "Ask", "Tables", "DAG", "Docs", "Dashboards"]);
    expect(shown.find((s) => s.id === "Configure").tabs).toEqual(["Settings", "Wiki"]);
    expect(tabAllowed("Ship", reads)).toBe(false);
    expect(sectionsFor(() => true)).toEqual(SECTIONS);
  });
});
