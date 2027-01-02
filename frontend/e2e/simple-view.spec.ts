/**
 * The simple view, from an empty workspace to a checked answer.
 *
 * Unlike the other specs this one starts its own server, because the flow
 * begins with a workspace that has no users and no data. It needs the `havn`
 * command on PATH (or in HAVN_BIN) and a built frontend:
 *
 *   npm run build && npx playwright test simple-view --trace off
 *
 * One screenshot per step is saved under test_screenshots/simple-view/<width>/.
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { appendFileSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

const HAVN = process.env.HAVN_BIN || "havn";
const SHOTS = join(dirname(fileURLToPath(import.meta.url)), "..", "test_screenshots", "simple-view");

const CONFIG = `
simple_view:
  enabled: true
  default_view: simple
  locale: nb
`;

const SETUP_CODE = "correct-horse-battery";

interface Workspace {
  url: string;
  stop: () => void;
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.on("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address() as AddressInfo;
      probe.close(() => resolve(port));
    });
  });
}

async function startWorkspace(): Promise<Workspace> {
  const root = mkdtempSync(join(tmpdir(), "havn-simple-"));
  const made = spawnSync(HAVN, ["init", "--empty", "demo"], { cwd: root, encoding: "utf8" });
  if (made.status !== 0) throw new Error(`havn init failed: ${made.error ?? made.stdout + made.stderr}`);
  const project = join(root, "demo");
  appendFileSync(join(project, "project.yml"), CONFIG);

  const port = await freePort();
  const url = `http://127.0.0.1:${port}`;
  const logFile = join(root, "serve.log");
  const log = openSync(logFile, "a");
  const server: ChildProcess = spawn(
    HAVN,
    ["serve", "--auth", "--schedule", "--project", project, "--port", String(port)],
    {
      cwd: root,
      stdio: ["ignore", log, log],
      // The sample company ends in a fixed month, so the numbers are the same on every run.
      env: { ...process.env, HAVN_DEMO_END_MONTH: "2026-11", HAVN_SETUP_CODE: SETUP_CODE, HAVN_REGISTRY_DIR: join(root, "registry") },
    },
  );
  const stop = () => {
    server.kill();
    rmSync(root, { recursive: true, force: true });
  };
  for (let i = 0; i < 120; i++) {
    if (server.exitCode !== null) break;
    const up = await fetch(`${url}/api/simple/config`).then((r) => r.ok, () => false);
    if (up) return { url, stop };
    await new Promise((r) => setTimeout(r, 250));
  }
  const output = readFileSync(logFile, "utf8");
  stop();
  throw new Error(`havn serve did not come up:\n${output}`);
}

const heading = (page: Page, name: string | RegExp) => page.getByRole("heading", { level: 1, name });
const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name });

for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test.describe(`simple view at ${viewport.width}`, () => {
    let workspace: Workspace;

    test.use({ viewport, locale: "nb-NO", timezoneId: "Europe/Oslo" });
    test.beforeAll(async () => {
      workspace = await startWorkspace();
    });
    test.afterAll(() => workspace?.stop());

    test("connects a source, answers a question and shows it in the engineer view", async ({ page }) => {
      test.setTimeout(180_000);
      const problems: string[] = [];
      page.on("pageerror", (e) => problems.push(e.message));
      // The steps are written for the look from before. HAVN_E2E_SHAPE=boards tries them in the other.
      await page.addInitScript((shape) => localStorage.getItem("havn_simple_shape") || localStorage.setItem("havn_simple_shape", shape), process.env.HAVN_E2E_SHAPE || "before");

      const dir = join(SHOTS, String(viewport.width));
      mkdirSync(dir, { recursive: true });
      const shot = async (name: string) => {
        // Steps slide in; a picture taken during that shows half a page.
        await page.waitForTimeout(400);
        await page.screenshot({ path: join(dir, `${name}.png`) });
      };
      const fits = async () => {
        const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(extra, "the page scrolls sideways").toBeLessThanOrEqual(0);
      };

      await test.step("1. the first user arrives at an empty simple view", async () => {
        await page.goto(workspace.url);
        await page.getByLabel("Oppsettskode").fill("not-the-code-at-all");
        await page.getByLabel("Brukernavn").fill("kari");
        await page.getByLabel("Passord").fill("a-long-password");
        await button(page, "Opprett konto").click();
        await expect(page.getByRole("alert")).toHaveText("Oppsettskoden stemmer ikke.");
        await fits();
        await shot("00-account");
        await page.getByLabel("Oppsettskode").fill(SETUP_CODE);
        await button(page, "Opprett konto").click();
        await expect(heading(page, "Få svar fra egne tall")).toBeVisible();
        await expect(page).toHaveURL(/\/simple$/);
        await expect(page.getByRole("main").getByRole("button", { name: "Koble til en datakilde" })).toHaveCount(1);
        await fits();
        await shot("01-empty");
      });

      await test.step("2. where the data is", async () => {
        await button(page, "Koble til en datakilde").click();
        await expect(heading(page, "Hvor ligger dataene?")).toBeVisible();
        await expect(button(page, /Eksempelfirma/)).toBeVisible();
        await expect(page.getByRole("textbox")).toBeVisible();
        await shot("02-source");
      });

      await test.step("3. personal data is hidden before anyone decides", async () => {
        await button(page, /Eksempelfirma/).click();
        await expect(heading(page, "Hvilke tabeller skal hentes?")).toBeVisible({ timeout: 30_000 });
        await expect(page.getByRole("checkbox", { checked: true })).toHaveCount(4);
        await fits();
        await shot("02-tables");
        await button(page, "Hent tabellene").click();
        await expect(heading(page, "Hva får språkmodellen se?")).toBeVisible({ timeout: 30_000 });
        for (const column of ["name", "contact_person", "email", "phone", "postal_address"]) {
          await expect(button(page, `Gjør synlig ${column} i Kunder`)).toBeVisible();
        }
        await expect(button(page, "Skjul amount_excl_vat i Fakturaer")).toBeVisible();
        await fits();
        await shot("03-columns");
      });

      await test.step("4. the source is ready", async () => {
        await button(page, "Lagre og fortsett").click();
        await expect(heading(page, "Kilden er klar")).toBeVisible({ timeout: 30_000 });
        await shot("04-source-ready");
      });

      await test.step("5. what to ask", async () => {
        await button(page, "Still det første spørsmålet").click();
        await expect(heading(page, "Hva vil du vite?")).toBeVisible();
        await expect(button(page, /per kunde|per måned|Kostnadene/)).toHaveCount(8);
        await expect(page.getByRole("textbox")).toBeVisible();
        await shot("05-goal");
      });

      await test.step("6. how it will be calculated", async () => {
        await button(page, /Omsetning per kunde per måned/).click();
        await expect(heading(page, "Omsetning per kunde per måned")).toBeVisible({ timeout: 30_000 });
        await expect(page.getByText("Kreditnotaer trekkes fra", { exact: false }).first()).toBeVisible();
        await expect(page.getByText("Du får")).toBeVisible();
        // A ready question keeps its tables and steps to itself until someone asks.
        await expect(page.getByText("landing.demo_invoice")).toBeHidden();
        await fits();
        await shot("06-plan");
      });

      await test.step("7. four tasks", async () => {
        await button(page, "Regn ut").click();
        await expect(heading(page, "Regner ut svaret")).toBeVisible();
        // One look at the whole list: the build can finish between two separate ones.
        await expect(page.getByRole("main").getByRole("listitem")).toContainText([
          "Skriver beregningene",
          "Kontrollerer dem",
          "Regner ut tallene",
          "Avstemmer mot kildene",
        ]);
        await shot("07-building");
      });

      await test.step("8. the answer and its checks", async () => {
        await expect(heading(page, "Svaret")).toBeVisible({ timeout: 60_000 });
        await expect(page.getByText(/^Kontrollert mot regnskapet\. Alle \d+ kontroller stemmer\.$/)).toBeVisible({ timeout: 60_000 });
        await expect(page.locator("figure svg")).toBeVisible();
        await fits();
        await shot("08-answer");
        await button(page, /Vis kontrollene/).click();
        const checks = page.getByRole("listitem");
        await expect(checks.filter({ hasText: "Hver sum stemmer med radene bak" })).toContainText("Stemmer");
        await expect(checks.filter({ hasText: "Salgsinntekter i hovedboken" })).toContainText(/Begge gir [\d\s]+,\d\d/);
        await button(page, "Vis tallene").click();
        await expect(page.locator(".sv-table")).toBeVisible();
        await fits();
        await shot("08-answer-open");
      });

      await test.step("9. the rows behind one number", async () => {
        const number = page.locator(".sv-table").getByRole("button").first();
        const value = ((await number.textContent()) ?? "").trim();
        await number.click();
        const panel = page.getByRole("dialog");
        await expect(panel).toContainText(`Radene gir ${value}, det samme som tallet du trykket på.`);
        expect(await panel.getByRole("row").count()).toBeGreaterThan(1);
        for (const table of ["gold.revenue_by_customer_month", "landing.demo_invoice"]) {
          await expect(panel.getByText(table, { exact: false }).first()).toBeAttached();
        }
        await shot("09-rows");
        await page.keyboard.press("Escape");
        await expect(panel).toBeHidden();
      });

      await test.step("10. confirm, schedule, and back to the front page", async () => {
        await button(page, "Dette stemmer").click();
        await expect(heading(page, "Hvor ofte skal tallene oppdateres?")).toBeVisible();
        await page.getByRole("radio", { name: /Hver morgen/ }).check();
        await button(page, "Lagre").click();
        await expect(heading(page, "Ferdig")).toBeVisible();
        await page.getByRole("link", { name: "Til forsiden" }).click();
        await expect(page).toHaveURL(/\/simple$/);
        await expect(page.getByRole("link", { name: /Omsetning per kunde per måned/ })).toBeVisible();
        await fits();
        await shot("10-home");
      });

      await test.step("11. the same workspace in the engineer view", async () => {
        await page.getByRole("link", { name: "Ingeniørvisning" }).click();
        await expect(page.locator(`[data-havn-guide="tabs"]`)).toBeVisible({ timeout: 15_000 });
        await expect(page.getByRole("heading", { name: "Pipeline health" })).toBeVisible();
        await page.waitForLoadState("networkidle");
        await expect(page.getByText("Welcome to havn"), "the tour opens where there are models").toHaveCount(0);
        await shot("11-engineer");

        await page.goto(`${workspace.url}/build/orchestration`);
        await expect(page.getByText("simple-demo_accounting")).toBeVisible();
        await expect(page.getByText("ingest/connector_demo_accounting.py").first()).toBeVisible();
        await shot("11-job");

        await page.goto(`${workspace.url}/observe/runs`);
        await button(page, "All entries").click();
        for (const run of ["connector_demo_accounting.py", "silver.sales_invoices", "gold.revenue_by_customer_month"]) {
          await expect(page.getByRole("main").getByText(run).first()).toBeAttached();
        }
        await shot("11-runs");

        // The graph is drawn on a canvas, so what it was given is read instead.
        const [graph] = await Promise.all([
          page.waitForResponse((r) => new URL(r.url()).pathname === "/api/dag"),
          page.goto(`${workspace.url}/data/dag`),
        ]);
        const { nodes, edges } = await graph.json();
        const path = [
          "script:ingest/connector_demo_accounting.py",
          "landing.demo_invoice",
          "bronze.acc_invoice",
          "silver.sales_invoices",
          "gold.revenue_by_customer_month",
        ];
        for (const [i, id] of path.entries()) {
          expect(nodes.map((n: { id: string }) => n.id)).toContain(id);
          if (i > 0) expect(edges).toContainEqual(expect.objectContaining({ source: path[i - 1], target: id }));
        }
        await expect(page.locator("canvas").first()).toBeVisible();
        await shot("11-dag");

        // The search lists every file at both widths; on a phone the file tree is behind "More".
        await page.goto(`${workspace.url}/build`);
        await button(page, /^Search models/).click();
        const search = page.getByPlaceholder("Search files, tables, commands...");
        for (const file of [
          "connector_demo_accounting.py",
          "acc_invoice.sql",
          "sales_invoices.sql",
          "revenue_by_customer_month.sql",
          "customer_revenue.yml",
          "simple-demo-accounting.yml",
        ]) {
          await search.fill(file);
          await expect(page.getByRole("option").filter({ hasText: file }).first()).toBeVisible();
        }
        await shot("11-files");
        await page.keyboard.press("Escape");
      });

      await test.step("12. and back to the simple view", async () => {
        await page.goto(`${workspace.url}/data`);
        await fits();
        const wayBack = { name: "Simple view" };
        if (viewport.width > 760) {
          await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", wayBack).click();
        } else {
          await expect(page.getByRole("banner").getByRole("link", wayBack)).toBeVisible();
          await button(page, "More").click();
          const more = page.getByRole("dialog", { name: "More" });
          await expect(more.getByRole("button", { name: "Settings" })).toBeVisible();
          await expect(more.getByRole("button", { name: "Logout" })).toBeVisible();
          await shot("12-more");
          await more.getByRole("link", wayBack).click();
        }
        await expect(page).toHaveURL(/\/simple$/);
        await expect(button(page, "Koble til en datakilde").first()).toBeVisible();
      });

      expect(problems).toEqual([]);
    });
  });
}
