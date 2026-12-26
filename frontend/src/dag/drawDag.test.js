import { describe, it, expect } from "vitest";
import { fitLabel } from "./drawDag";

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
