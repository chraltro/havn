/** Moving around the engineer UI, shared by the specs. */
import { expect, type Page } from "@playwright/test";

/** Every page: the section in the rail and the tab in the bar under the header. */
const PAGES: Record<string, { section: string; path: string }> = {
  Home: { section: "Home", path: "/" },
  Editor: { section: "Build", path: "/build" },
  Orchestration: { section: "Build", path: "/build/orchestration" },
  Git: { section: "Build", path: "/build/git" },
  Query: { section: "Data", path: "/data" },
  Ask: { section: "Data", path: "/data/ask" },
  Tables: { section: "Data", path: "/data/tables" },
  DAG: { section: "Data", path: "/data/dag" },
  Dashboards: { section: "Data", path: "/data/dashboards" },
  Subscriptions: { section: "Data", path: "/data/reports" },
  "Data Sources": { section: "Data", path: "/data/data-sources" },
  Quality: { section: "Observe", path: "/observe" },
  Performance: { section: "Observe", path: "/observe/performance" },
  Live: { section: "Observe", path: "/observe/live" },
  "Unit Tests": { section: "Observe", path: "/observe/unit-tests" },
  "Schema drift": { section: "Observe", path: "/observe/schema-drift" },
  Diff: { section: "Observe", path: "/observe/diff" },
  Runs: { section: "Observe", path: "/observe/runs" },
  Ship: { section: "Ship", path: "/ship" },
  Settings: { section: "Settings", path: "/settings" },
  Masking: { section: "Settings", path: "/settings/masking" },
  Governance: { section: "Settings", path: "/settings/governance" },
  Wiki: { section: "Settings", path: "/settings/wiki" },
  Docs: { section: "Data", path: "/data/docs" },
};

export const ALL_PAGES = Object.keys(PAGES);

export const main = (page: Page) => page.locator("[role=main]");
export const sidebar = (page: Page) => page.locator(`[data-havn-guide="sidebar"]`);

/** Open the app at Home without the first-visit tour. */
export async function openApp(page: Page) {
  // The key of the "seen the tour" flag ends in the project's name.
  await page.addInitScript(() => {
    const getItem = Storage.prototype.getItem;
    Storage.prototype.getItem = function (key: string) {
      return String(key).startsWith("havn_onboarding_completed") ? "true" : getItem.call(this, key);
    };
  });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible({ timeout: 15_000 });
}

/** Go to a page the way a person does: the rail, then the tab. */
export async function goTo(page: Page, name: string) {
  const target = PAGES[name];
  if (!target) throw new Error(`Unknown page: ${name}`);
  await page.locator(`[data-havn-guide="tabs"] .havn-rail-item`).filter({ hasText: target.section }).click();
  if (name !== target.section && name !== "Settings") {
    const tabs = page.locator(".havn-subtabs [data-havn-tab]");
    await expect(tabs.first()).toBeVisible();
    const tab = tabs.getByText(name, { exact: true });
    // Those fewer people open stand under More.
    if (await tab.count()) await tab.click();
    else {
      await page.locator(".havn-subtabs-more").click();
      await page.getByRole("menuitem", { name: new RegExp(`^${name}`) }).click();
    }
  }
  await expect.poll(() => new URL(page.url()).pathname).toBe(target.path);
}

/** Open a folder in the file tree, unless it is open. */
export async function openFolder(page: Page, ...names: string[]) {
  for (const name of names) {
    const folder = sidebar(page).getByRole("treeitem", { name, exact: true }).first();
    if ((await folder.getAttribute("aria-expanded")) === "false") {
      await folder.locator("[data-havn-file]").first().click();
    }
  }
}

export const file = (page: Page, name: string) =>
  sidebar(page).locator("[data-havn-file]").filter({ hasText: name }).first();
