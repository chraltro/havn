import { describe, expect, it } from "vitest";
import { grainOfName, plainName } from "./plainName";

describe("plainName", () => {
  it("writes a column name for people", () => {
    expect(["gross_margin_vs_last_year_pct", "revenue_nok", "amount_ex_vat", "city", "customer_id"].map(plainName))
      .toEqual(["Gross margin vs last year, %", "Revenue NOK", "Amount ex VAT", "City", "Customer ID"]);
  });
  it("leaves a name somebody wrote for people alone", () => {
    expect(["Revenue, NOK", "iPhone", "Kr per kg", "beløp"].map(plainName)).toEqual(["Revenue, NOK", "iPhone", "Kr per kg", "beløp"]);
  });
  it("knows a period by its name", () => {
    expect(["month", "invoice_month", "month_start", "order_date", "today"].map(grainOfName)).toEqual(["month", "month", "month", null, null]);
  });
});
