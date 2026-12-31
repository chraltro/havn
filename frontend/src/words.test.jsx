// @vitest-environment node
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { differences } from "../i18n/list";
import i18n, { wrap, wrapped } from "../i18n/wrap";
import own from "./words.nb.json";

const brought = import.meta.glob("./together/words.nb.json", { eager: true, import: "default" });
const nb = Object.assign({}, own, ...Object.values(brought));

const said = (code, file = "x.jsx") => wrap(code, file)?.texts ?? [];
const slots = (s) => new Set([...s.matchAll(/\{(\d+)(?:\|[^}]*)?\}/g)].map((m) => m[1]));

describe("the engineer view's Norwegian", () => {
  it("covers every text, and nothing else (node i18n/list.js lists them)", () => {
    expect(differences()).toEqual({ missing: [], unused: [] });
  });

  it("has no value the English does not have, and drops none but an ending", () => {
    for (const [en, no] of Object.entries(nb)) {
      const has = slots(en);
      expect([...slots(no)].filter((n) => !has.has(n)), en).toEqual([]);
      // "{0} row{1}": the ending goes, the word is chosen by the count.
      expect([...has].filter((n) => !slots(no).has(n) && !new RegExp(`\\w\\{${n}\\}`).test(en)), en).toEqual([]);
    }
  });
});

describe("the texts that are looked up", () => {
  it("are what is shown, with the values in their places", () => {
    expect(said('const a = <p title="Say it">Built {n} of {all} tables</p>;')).toEqual(["Say it", "Built {0} of {1} tables"]);
    expect(said("const a = () => setError(`Could not save ${name}`);")).toEqual(["Could not save {0}"]);
    expect(said("const a = `${n} s ago`;")).toEqual(["{0} s ago"]);
  });

  it("are not code, class names or what is compared", () => {
    expect(said('const a = <code className="btn primary big">havn serve</code>;')).toEqual([]);
    expect(said('const a = { transition: "opacity 0.1s ease", sql: "SELECT * FROM a" };')).toEqual([]);
    expect(said('const a = tab === "All checks" ? show("All checks") : null;')).toEqual([]);
    expect(said("const a = `every ${n} ${unit}`;")).toEqual([]);
  });

  it("are the engineer view's own", () => {
    expect(wrapped("HomePanel.jsx")).toBe(true);
    for (const path of ["simple/Home.tsx", "charts/Bars.tsx", "together/PublishedDashboard.jsx", "api.ts", "HomePanel.test.jsx"]) expect(wrapped(path), path).toBe(false);
  });

  it("are only in this folder, also when the checkout is in one called src", () => {
    const { transform } = i18n();
    const here = fileURLToPath(new URL(".", import.meta.url));
    expect(transform('const a = <p>Say it</p>;', `${here}HomePanel.jsx`).code).toContain('$t("Say it")');
    expect(transform('const a = <p>Say it</p>;', `${here}simple/Home.tsx`)).toBeNull();
    expect(transform('const a = "Say it";', "/src/frontend/node_modules/x/src/index.js")).toBeNull();
  });
});

describe("a text", () => {
  afterEach(() => vi.unstubAllGlobals());
  const load = async (chosen) => {
    vi.resetModules();
    vi.stubGlobal("localStorage", { getItem: () => chosen, setItem() {} });
    vi.stubGlobal("window", { localStorage: globalThis.localStorage });
    vi.stubGlobal("document", { documentElement: {} });
    const words = await import("./words");
    await words.readWords();
    return words;
  };

  it("from the server is found by its sentence, with its values kept", async () => {
    const { $said } = await load("nb");
    expect($said("8 tables behind the dashboards have no schedule")).toBe("8 tabeller bak dashbordene har ingen tidsplan");
    expect($said("gold.a, silver.b, gold.c and 5 more. Their numbers change only when somebody runs it.")).toBe("gold.a, silver.b, gold.c og 5 til. Tallene endres bare når noen kjører dem.");
    expect($said("New data was loaded, and it uses current_date")).toBe("Nye data er lastet, og den bruker current_date");
    expect($said("landing.orders, silver.a changed")).toBe("landing.orders, silver.a endret");
    expect($said("Something it has never said")).toBe("Something it has never said");
    expect((await load("en")).$said("orders is held")).toBe("orders is held");
  });

  it("is English until somebody chooses", async () => {
    const { $f, $locale, $t } = await load(null);
    expect([$locale(), $t("Settings"), $f("{0} row{1}", [2, "s"])]).toEqual(["en", "Settings", "2 rows"]);
  });

  it("is Norwegian for who chose it, with the word its count needs", async () => {
    const { $f, $locale, $p, $t } = await load("nb");
    expect([$locale(), $t("Settings"), $t("orders.sql")]).toEqual(["nb", "Innstillinger", "orders.sql"]);
    expect([$f("{0} file{1}", [1, ""]), $f("{0} file{1}", [3, "s"])]).toEqual(["1 fil", "3 filer"]);
    expect(renderToStaticMarkup($p("{0} ago", [createElement("b", null, "5 min")]))).toBe("<b>5 min</b> siden");
  });
});
