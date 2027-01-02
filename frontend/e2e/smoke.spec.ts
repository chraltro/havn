/**
 * Every page of the engineer UI loads and shows the project's data.
 *
 * Needs a server on the sample project, run once:
 *   havn init demo && cd demo && havn jobs run full-refresh && havn serve
 *
 * Then from frontend/:
 *   npx playwright test smoke
 */
import { test, expect } from "@playwright/test";
import { ALL_PAGES, file, goTo, main, openApp, openFolder, sidebar } from "./shell";

const MODELS = [
  "bronze.earthquakes", "silver.earthquake_daily", "silver.earthquake_events", "gold.earthquake_summary",
  "gold.magnitude_frequency", "gold.region_risk", "gold.top_earthquakes",
];

test.describe("havn UI smoke tests", () => {
  test.beforeEach(async ({ page }) => {
    await openApp(page);
  });

  test("Home shows the pipeline's health and the layers", async ({ page }) => {
    await expect(main(page).getByRole("heading", { name: "Pipeline health" })).toBeVisible();
    await expect(main(page).getByRole("button", { name: /^Models\s*7/ })).toBeVisible();
    await expect(main(page).getByRole("button", { name: /^Last run/ })).toContainText("success");
    await expect(main(page).getByRole("button", { name: /^top_earthquakes/ })).toBeVisible();
  });

  test("Home's figures lead to their pages", async ({ page }) => {
    await main(page).getByRole("button", { name: "All runs" }).click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/observe/runs");
    await page.goBack();
    await main(page).getByRole("button", { name: /^Checks passing/ }).click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/observe");
  });

  test("header has Run with a menu", async ({ page }) => {
    const actions = page.locator(`[data-havn-guide="actions"]`);
    await expect(actions.getByRole("button", { name: "Run pipeline" })).toBeEnabled();
    await actions.getByRole("button", { name: "Open run menu" }).click();
    await expect(page.getByRole("menu", { name: "Pipeline actions" })).toContainText("Skip unchanged");
  });

  test("Editor shows the file tree and opens a SQL model", async ({ page }) => {
    await goTo(page, "Editor");
    for (const folder of ["ingest", "transform", "export"]) {
      await expect(sidebar(page).getByRole("treeitem", { name: folder, exact: true })).toBeVisible();
    }
    await openFolder(page, "transform", "bronze");
    await file(page, "earthquakes.sql").click();
    await expect(page.locator(".monaco-editor .view-lines").first()).toContainText("SELECT", { timeout: 15_000 });
    await expect(page.getByLabel("Model lineage")).toContainText("landing.earthquakes");
  });

  test("a notebook opens in the editor with its cells", async ({ page }) => {
    await goTo(page, "Editor");
    await openFolder(page, "notebooks");
    await file(page, "explore.dpnb").click();
    await expect(main(page).getByRole("button", { name: /Run all/ })).toBeVisible();
    await expect(main(page)).toContainText("SELECT");
  });

  test("Orchestration lists the sample's jobs", async ({ page }) => {
    await goTo(page, "Orchestration");
    await expect(main(page).getByText("full-refresh", { exact: true })).toBeVisible();
    await expect(main(page).getByText("incremental", { exact: true })).toBeVisible();
  });

  test("Query has the editor and the tables beside it", async ({ page }) => {
    await goTo(page, "Query");
    await expect(page.getByLabel("SQL query editor")).toBeVisible();
    await expect(main(page).getByRole("button", { name: "Run query" })).toBeVisible();
    await expect(main(page).getByRole("button", { name: "Show columns of gold.region_risk" })).toBeVisible();
  });

  test("Tables shows a table's columns and rows", async ({ page }) => {
    await goTo(page, "Tables");
    await main(page).getByRole("button", { name: "top_earthquakes", exact: true }).click();
    await expect(main(page).getByRole("columnheader", { name: /event_id/ }).first()).toBeVisible();
    await expect(main(page).locator("tbody tr").first()).not.toBeEmpty();
  });

  test("DAG draws the models", async ({ page }) => {
    await goTo(page, "DAG");
    await expect(main(page).locator("canvas")).toBeVisible();
    await page.getByLabel("Graph selector").fill("+gold.region_risk");
    await main(page).getByRole("button", { name: "Preview" }).click();
    // region_risk, earthquake_events and bronze.earthquakes
    await expect(main(page).getByText(/^3\b.*(match|model)/)).toBeVisible();
  });

  test("DAG Rewind replaces the graph tools with the runs", async ({ page }) => {
    await goTo(page, "DAG");
    await main(page).getByRole("button", { name: "Rewind" }).click();
    await expect(page.getByLabel("Graph selector")).toHaveCount(0);
    await expect(
      main(page).getByRole("button", { name: /^Run \d+ of \d+/ }).first()
        .or(main(page).getByText("No pipeline runs recorded", { exact: false })),
    ).toBeVisible();
  });

  test("Data Sources offers connectors and file upload", async ({ page }) => {
    await goTo(page, "Data Sources");
    await expect(main(page).getByText(/upload/i).first()).toBeVisible();
    await expect(main(page).getByText(/PostgreSQL/i).first()).toBeVisible();
  });

  test("Quality shows freshness, profiles, assertions and contracts", async ({ page }) => {
    await goTo(page, "Quality");
    for (const model of MODELS) await expect(main(page).locator("tbody tr").filter({ hasText: model })).toHaveCount(1);
    await main(page).getByRole("tab", { name: "Profiles", exact: true }).click();
    await expect(main(page).getByText("bronze.earthquakes").first()).toBeVisible();
    await main(page).getByRole("tab", { name: "Assertions", exact: true }).click();
    await expect(main(page).getByText("PASS").first()).toBeVisible();
    await main(page).getByRole("button", { name: /bronze\.earthquakes/ }).click();
    await expect(main(page).getByText("row_count > 0").first()).toBeVisible();
    await main(page).getByRole("tab", { name: "Contracts", exact: true }).click();
    await expect(main(page).getByRole("button", { name: /Run contracts/ })).toBeVisible();
  });

  test("Schema drift checks the sources", async ({ page }) => {
    await goTo(page, "Schema drift");
    await main(page).getByRole("button", { name: "Run schema check" }).click();
    await expect(main(page).getByText(/source\(s\) checked/)).toBeVisible({ timeout: 15_000 });
  });

  test("Diff compares the changed models", async ({ page }) => {
    await goTo(page, "Diff");
    await main(page).getByRole("button", { name: "Run diff comparison" }).click();
    await expect(main(page).getByText(/\d+ unchanged models?/)).toBeVisible({ timeout: 20_000 });
  });

  test("Runs lists the full refresh and its steps", async ({ page }) => {
    await goTo(page, "Runs");
    await expect(main(page).getByText("success").first()).toBeVisible();
    await main(page).getByRole("button", { name: "All entries" }).click();
    await expect(main(page).locator("tbody tr").filter({ hasText: "gold.earthquake_summary" }).first()).toContainText("success");
  });

  test("Masking offers a first policy", async ({ page }) => {
    await goTo(page, "Masking");
    await expect(main(page).getByText("Masking Policies", { exact: true })).toBeVisible();
    await main(page).getByRole("button", { name: /Add policy/ }).first().click();
    await expect(main(page).getByText(/method/i).first()).toBeVisible();
  });

  test("Wiki opens a page from its list", async ({ page }) => {
    await goTo(page, "Wiki");
    await main(page).getByRole("button", { name: "SQL Transforms", exact: true }).click();
    await expect(main(page).getByRole("heading", { name: "SQL Transforms" }).first()).toBeVisible();
  });

  test("Docs lists the tables with their columns", async ({ page }) => {
    await goTo(page, "Docs");
    await expect(main(page).getByText(/^\d+ tables$/)).toBeVisible();
    await main(page).getByRole("button", { name: /^region_risk/ }).click();
    await expect(main(page).getByText("gold.region_risk").first()).toBeVisible();
    await expect(main(page).getByRole("heading", { name: /^Columns \(\d+\)/ })).toBeVisible();
  });

  test("Settings shows all its sections", async ({ page }) => {
    await goTo(page, "Settings");
    for (const name of ["Colors", "Fonts", "Scheduler", "Secrets (.env)", "Users", "Alerts"]) {
      await expect(main(page).getByRole("heading", { name, exact: true })).toBeVisible();
    }
  });

  test("no errors on any page", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => { if (msg.type() === "error") errors.push(msg.text()); });
    for (const name of ALL_PAGES) {
      await goTo(page, name);
      await page.waitForLoadState("networkidle");
      await expect(main(page)).not.toContainText(/something went wrong/i);
    }
    expect(errors).toEqual([]);
  });
});
