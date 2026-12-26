import { describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { SECTIONS, tabToPath, pathToTab, dashboardPath, pathToDashboard, canonicalPath, navigationForAgent, placeForAgent } from "./navigation";
import NavRail from "./NavRail";
import { isProductionEnv } from "./EnvironmentSwitcher";

describe("navigation routes", () => {
  it("maps every tab to a URL and back", () => {
    for (const section of SECTIONS) {
      const tabs = section.tabs.length ? section.tabs : [section.id];
      for (const tab of tabs) expect(pathToTab(tabToPath(tab))).toBe(tab);
    }
  });

  it("puts Home at / and a section's default tab at the section path", () => {
    expect(tabToPath("Overview")).toBe("/");
    expect(tabToPath("Ship")).toBe("/ship");
    expect(tabToPath("Editor")).toBe("/build");
    expect(tabToPath("Data Sources")).toBe("/data/data-sources");
    expect(tabToPath("Settings")).toBe("/settings");
  });

  it("keeps the pre-rail URLs working", () => {
    expect(pathToTab("/develop")).toBe("Editor");
    expect(pathToTab("/develop/git")).toBe("Git");
    // Data Sources moved from Develop to Data; its old URL still finds it.
    expect(pathToTab("/develop/data-sources")).toBe("Data Sources");
    expect(pathToTab("/explore/dag")).toBe("DAG");
    expect(pathToTab("/configure/masking")).toBe("Masking");
    expect(pathToTab("/nowhere")).toBe("Overview");
  });

  it("gives one dashboard a path of its own under the Dashboards tab", () => {
    expect(dashboardPath()).toBe("/data/dashboards");
    expect(dashboardPath("Ab-1")).toBe("/data/dashboards/Ab-1");
    expect(dashboardPath("a b", { widget: "w/1" })).toBe("/data/dashboards/a%20b?widget=w%2F1");
    expect(dashboardPath("d1", { edit: true })).toBe("/data/dashboards/d1?edit=1");
    expect(pathToTab("/data/dashboards/Ab-1")).toBe("Dashboards");
    // The id keeps its letters as they are written.
    expect(pathToDashboard("/data/dashboards/Ab-1/")).toBe("Ab-1");
    expect(pathToDashboard("/data/dashboards/a%20b")).toBe("a b");
    for (const path of ["/data/dashboards", "/data/reports/d1", "/nowhere/dashboards/d1", "/data/dashboards/d1/more", "/data/dashboards/%E0%A4%A"])
      expect(pathToDashboard(path), path).toBeNull();
  });

  it("converges an old path on the current one and keeps the dashboard it names", () => {
    expect(canonicalPath("/explore/dashboards/d1")).toBe("/data/dashboards/d1");
    expect(canonicalPath("/explore/dashboards")).toBe("/data/dashboards");
    expect(canonicalPath("/develop/git/x")).toBe("/build/git");
    expect(canonicalPath("/nowhere")).toBe("/");
  });
});

describe("what the agent sidebar is told", () => {
  it("describes every page in the menu", () => {
    const menu = navigationForAgent();
    expect(menu.map((s) => s.name)).toEqual(SECTIONS.map((s) => s.label));
    for (const s of menu) for (const page of s.tabs.length ? s.tabs : [s]) expect(page.about, page.name).not.toBe("");
  });

  it("names what is open, and only what that tab shows", () => {
    const open = { activeFile: "transform/gold/a.sql", dirty: true, selectedTable: "gold.a" };
    expect(placeForAgent({ activeTab: "Editor", ...open })).toEqual({ tab: "Editor", section: "Build", file: "transform/gold/a.sql", unsaved: true });
    expect(placeForAgent({ activeTab: "Tables", ...open })).toEqual({ tab: "Tables", section: "Data", table: "gold.a" });
    expect(placeForAgent({ activeTab: "Overview", ...open })).toEqual({ tab: "Home", section: "Home" });
  });
});

describe("NavRail", () => {
  it("marks the active destination and shows the attention badge", () => {
    const onNavigate = vi.fn();
    render(<NavRail sections={SECTIONS} activeSection="Observe" onNavigate={onNavigate}
                    agentOpen={false} onToggleAgent={vi.fn()} badges={{ Observe: 3 }} />);
    const observe = screen.getByRole("button", { name: /Observe/ });
    expect(observe.getAttribute("aria-current")).toBe("page");
    expect(screen.getByLabelText("3 need attention")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^Ship/ }));
    expect(onNavigate).toHaveBeenCalledWith("Ship");
  });

  it("keeps settings with the secondary items", () => {
    render(<NavRail sections={SECTIONS} activeSection="Overview" onNavigate={vi.fn()}
                    agentOpen onToggleAgent={vi.fn()} />);
    expect(screen.getByRole("button", { name: /Settings/ }).dataset.secondary).toBe("true");
    expect(screen.getByRole("button", { name: /Agent/ }).getAttribute("aria-pressed")).toBe("true");
  });
});

describe("isProductionEnv", () => {
  it("recognises production names only", () => {
    for (const n of ["prod", "PROD", "production", "prd", "live", "prod-eu"]) expect(isProductionEnv(n)).toBe(true);
    for (const n of ["dev", "staging", "preprod", "product", "", null]) expect(isProductionEnv(n)).toBe(false);
  });
});
