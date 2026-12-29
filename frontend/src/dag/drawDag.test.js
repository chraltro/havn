import { describe, it, expect } from "vitest";
import { fitLabel, foldLabel } from "./drawDag";
import { layoutDAG } from "./layout";

// Six pixels a letter, as a canvas would measure a fixed-width face.
const ctx = { measureText: (t) => ({ width: t.length * 6 }) };

describe("fitLabel", () => {
  it("leaves a name that fits as it is", () => {
    expect(fitLabel(ctx, "acc_invoice.sql", 140)).toBe("acc_invoice.sql");
  });

  it("keeps both ends of a name that is too long", () => {
    const cut = fitLabel(ctx, "top_ten_customers_revenue_by_customer_month.sql", 140);
    expect(cut.length * 6).toBeLessThanOrEqual(140);
    expect(cut.startsWith("top_ten_cus")).toBe(true);
    expect(cut.endsWith("month.sql")).toBe(true);
    expect(cut).toContain("\u2026");
  });
});

describe("foldLabel", () => {
  it("folds a long name after an underscore, and loses none of it", () => {
    const names = ["gross_margin_vs_last_year_month.sql", "gross_margin_vs_last_year_ledger_month.sql"];
    const folded = names.map((n) => foldLabel(ctx, n, 162));
    expect(folded).toEqual([["gross_margin_vs_last_year_", "month.sql"], ["gross_margin_vs_last_year_", "ledger_month.sql"]]);
  });

  it("keeps the ending with the name", () => {
    expect(foldLabel(ctx, "revenue_by_customer_month.sql", 162)).toEqual(["revenue_by_customer_", "month.sql"]);
  });

  it("keeps a short name on one line, and cuts only what two lines cannot hold", () => {
    expect(foldLabel(ctx, "orders.sql", 162)).toEqual(["orders.sql"]);
    expect(foldLabel(ctx, "a".repeat(80), 162)[0]).toContain("\u2026");
  });
});

describe("the columns of the graph", () => {
  const node = (id) => ({ id, label: id, schema: id.split(".")[0], type: "table" });
  const edge = (source, target) => ({ source, target });
  const column = (ids, edges) => {
    const { positions } = layoutDAG(ids.map(node), edges);
    return (id) => positions[id].x;
  };

  it("keeps every silver model right of every bronze one, also one that reads landing", () => {
    const x = column(["landing.a", "bronze.b", "bronze.c", "silver.d", "silver.straight", "gold.e", "gold.f"], [
      edge("landing.a", "bronze.b"), edge("bronze.b", "bronze.c"), edge("bronze.c", "silver.d"),
      edge("landing.a", "silver.straight"), edge("silver.straight", "gold.e"), edge("gold.e", "gold.f"),
    ]);
    expect(x("silver.straight")).toBe(x("silver.d"));
    expect(x("silver.straight")).toBeGreaterThan(x("bronze.c"));
    expect(x("bronze.c")).toBeGreaterThan(x("bronze.b"));
    expect(x("gold.f")).toBeGreaterThan(x("gold.e"));
  });

  it("follows the arrows where a project has other schemas, or reads against the layers", () => {
    const other = column(["staging.a", "marts.b"], [edge("staging.a", "marts.b")]);
    expect(other("marts.b")).toBeGreaterThan(other("staging.a"));
    const back = column(["gold.a", "silver.b"], [edge("gold.a", "silver.b")]);
    expect(back("silver.b")).toBeGreaterThan(back("gold.a"));
  });
});
