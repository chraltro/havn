/**
 * What people do in the engineer UI: run a query and read the answer, export
 * it, look at a table, build a model, follow the lineage.
 *
 * Needs a server on the sample project, run once:
 *   havn init demo && cd demo && havn jobs run full-refresh && havn serve
 *
 * Then from frontend/:
 *   npx playwright test interactions
 */
import fs from "node:fs";
import { test, expect, type Page } from "@playwright/test";
import { file, goTo, main, openApp, openFolder, sidebar } from "./shell";

async function runQuery(page: Page, sql: string) {
  await page.getByLabel("SQL query editor").fill(sql);
  await main(page).getByRole("button", { name: "Run query" }).click();
}

const row = (page: Page, n: number) => main(page).locator("tbody tr").nth(n);

test.beforeEach(async ({ page }) => {
  await openApp(page);
});

test.describe("Query", () => {
  test.beforeEach(async ({ page }) => {
    await goTo(page, "Query");
  });

  test("shows the result of a SELECT", async ({ page }) => {
    await runQuery(page, "SELECT 42 AS answer, 'hello' AS greeting");
    await expect(main(page).getByRole("columnheader", { name: /answer/ })).toBeVisible();
    await expect(main(page).getByRole("cell", { name: "42", exact: true })).toBeVisible();
    await expect(main(page).getByRole("cell", { name: "hello", exact: true })).toBeVisible();
  });

  test("reads the pipeline's tables", async ({ page }) => {
    await runQuery(page, "SELECT count(*) > 0 AS filled, min(magnitude) >= 4.5 AS strong FROM gold.top_earthquakes");
    await expect(main(page).getByRole("cell", { name: "true", exact: true })).toHaveCount(2);
  });

  test("sorts by a column", async ({ page }) => {
    await runQuery(page, "SELECT * FROM (VALUES (2, 'two'), (1, 'one'), (3, 'three')) t(n, word)");
    await expect(row(page, 0)).toContainText("two");
    const header = main(page).getByRole("columnheader", { name: /^n\b/ });
    await header.click();
    await expect(row(page, 0)).toContainText("one");
    await header.click();
    await expect(row(page, 0)).toContainText("three");
  });

  test("exports the result as CSV", async ({ page }) => {
    await runQuery(page, "SELECT 1 AS x, 'a,b' AS y");
    await expect(main(page).getByRole("cell", { name: "a,b" })).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      main(page).getByRole("button", { name: "Export CSV" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/\.csv$/);
    const csv = fs.readFileSync(await download.path(), "utf8").replace(/^\uFEFF/, "").trim().split(/\r?\n/);
    expect(csv).toEqual(["x,y", '1,"a,b"']);
  });

  test("shows the error of invalid SQL", async ({ page }) => {
    await runQuery(page, "SELECTT BROKEN SQL");
    await expect(main(page).getByText(/syntax error|parser error/i).first()).toBeVisible();
    await expect(main(page).getByRole("cell")).toHaveCount(0);
  });
});

test("Tables previews a table picked in the sidebar", async ({ page }) => {
  await goTo(page, "Tables");
  await sidebar(page).getByText("earthquake_summary", { exact: true }).click();
  await expect(main(page).getByRole("columnheader", { name: /event_date/ }).first()).toBeVisible();
  await expect(main(page).locator("tbody tr").filter({ hasText: /[A-Z][a-z]{2} \d{1,2}, \d{4}/ }).first()).toBeVisible();
});

test("a model is previewed and built from the editor", async ({ page }) => {
  await goTo(page, "Editor");
  await openFolder(page, "transform", "gold");
  await file(page, "top_earthquakes.sql").click();
  await expect(main(page).locator(".view-lines").first()).toContainText("silver.earthquake_events", { timeout: 15_000 });

  await main(page).getByRole("button", { name: /^Preview/ }).first().click();
  await expect(main(page).locator("tbody td").first()).toBeVisible();

  await main(page).getByRole("button", { name: "Build model", exact: true }).click();
  await expect(main(page).getByText("Pipeline Complete", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("region", { name: "Output" })).toContainText("gold.top_earthquakes");
});

test("unsaved changes are not lost by opening another file", async ({ page }) => {
  await goTo(page, "Editor");
  await openFolder(page, "transform", "gold");
  await file(page, "top_earthquakes.sql").click();
  const editor = main(page).locator(".monaco-editor").first();
  await editor.click({ timeout: 15_000 });
  await page.keyboard.press("Control+End");
  await page.keyboard.type("\n-- unsaved words");

  await file(page, "earthquake_summary.sql").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Unsaved changes");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(main(page).locator(".view-lines").first()).toContainText(/unsaved\swords/);

  await file(page, "earthquake_summary.sql").click();
  await dialog.getByRole("button", { name: "Discard" }).click();
  await expect(page.getByLabel("Model lineage")).toContainText("silver.earthquake_daily");
});

test("clicking a node of the DAG shows its columns", async ({ page }) => {
  await goTo(page, "DAG");
  const canvas = main(page).locator("canvas");
  const box = (await canvas.boundingBox())!;
  // From the right, where the models are (ingest scripts have no columns).
  // The graph is fitted and centred; the pointer turns into a hand over a node.
  await expect(async () => {
    for (let x = box.x + box.width - 20; x > box.x; x -= 40) {
      await page.mouse.move(x, box.y + box.height / 2);
      if ((await canvas.evaluate((c) => (c as HTMLElement).style.cursor)) === "pointer") return;
    }
    throw new Error("no node on the middle line");
  }).toPass();
  await page.mouse.down();
  await page.mouse.up();
  await expect(main(page).getByText("Column lineage", { exact: false }).first()).toBeVisible();
});

test("Runs opens the steps of a run", async ({ page }) => {
  await goTo(page, "Runs");
  await main(page).getByRole("button", { name: "All entries" }).click();
  const step = main(page).locator("tbody tr").filter({ hasText: "earthquakes.dpnb" }).first();
  await expect(step).toContainText("ingest");
  await expect(step).toContainText("success");
});
