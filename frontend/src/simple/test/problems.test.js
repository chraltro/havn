import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { problem, SENTENCES } from "../problems";

const SERVER = join(__dirname, "../../../../src/havn");
const read = (at) => readFileSync(join(SERVER, at), "utf8");

/** Every sentence a page can be refused with, as the server writes it, with something in place of what varies. */
function refusals() {
  const pages = readdirSync(join(SERVER, "server/routes/simple")).filter((f) => f.endsWith(".py"));
  const routes = ["wizard.py", ...pages.map((f) => `simple/${f}`)];
  const found = [];
  for (const f of routes)
    for (const m of read(`server/routes/${f}`).matchAll(/HTTPException\(\d+,\s*(f?)"((?:[^"\\]|\\.)*)"/g)) found.push(m[2]);
  for (const f of ["engine/dashboards/store.py", "engine/wizard/plans/by_hand.py"])
    for (const m of read(f).matchAll(/raise (?:DashboardError|ValueError)\(\s*(f?)"((?:[^"\\]|\\.)*)"/g)) found.push(m[2]);
  return found.map((s) => s.replace(/\{[^{}]*\}/g, "7"));
}
// Only the engineer's editor, the project's own files and calls made by hand can cause these.
const NEVER = /^(source must be|source_ref must|Invalid widget_type|unknown widget fields|unknown dashboard field|Not found$|7$|; $|Begin a merge with POST)/;

describe("what went wrong", () => {
  it("has a Norwegian sentence for everything the server refuses with", () => {
    const all = refusals();
    expect(all.length).toBeGreaterThan(40);
    expect(all.filter((s) => !NEVER.test(s) && !SENTENCES.some(([p]) => p.test(s)))).toEqual([]);
  });

  it("says it in the reader's language, without a status", () => {
    const full = new Error("Error (400): a dashboard holds at most 100 answers");
    expect(problem("nb", full)).toBe("Det er plass til 100 svar på et dashbord. Ta bort et først.");
    expect(problem("en", full)).toBe("A dashboard holds at most 100 answers.");
    expect(problem("nb", new Error("Network error: Unable to reach the server. Check that havn is running."))).toMatch(/^Ingen nett/);
    expect(problem("nb", new Error("Server error (502). The server may be restarting."))).toBe("Noe gikk galt på serveren. Prøv igjen.");
    expect(problem("nb", new Error("Error (403): Permission denied: requires write"))).toBe("Brukeren din har ikke lov til dette.");
    expect(problem("en", new Error("Error (404): Dashboard not found"))).toBe("Dashboard not found.");
  });

  it("leaves what the server wrote for the page as it is", () => {
    expect(problem("nb", new Error("Error (400): Filen er for stor."))).toBe("Filen er for stor.");
  });
});
