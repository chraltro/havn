import { describe, expect, it } from "vitest";
import { amountColumn, categoryColumn, tablesBySchema } from "./widgetPresets";
import { buildSQL } from "./WidgetEditor";

const col = (name, type = "VARCHAR") => ({ name, type });
const isText = (c) => c.type === "VARCHAR";
const isNumber = (c) => c.type !== "VARCHAR";

describe("what a quick start picks", () => {
  it("splits by a column that names things, and passes over the ones that tell rows apart", () => {
    const invoice = [col("invoice_id"), col("invoice_number"), col("customer_id"), col("customer_name"), col("amount_ex_vat", "DECIMAL")];
    expect(categoryColumn(invoice, isText).name).toBe("customer_name");
    expect(categoryColumn([col("order_id"), col("channel")], isText).name).toBe("channel");
    expect(categoryColumn([col("order_id")], isText).name).toBe("order_id");
    expect(categoryColumn([], isText)).toBeNull();
  });

  it("adds up an amount before a number that identifies a row", () => {
    expect(amountColumn([col("customer_no", "INTEGER"), col("amount", "DECIMAL")], isNumber).name).toBe("amount");
    expect(amountColumn([col("line_no", "INTEGER")], isNumber).name).toBe("line_no");
  });
});

describe("the tables someone chooses between", () => {
  const tables = [
    { schema: "_havn", name: "run_log" },
    { schema: "landing", name: "orders" },
    { schema: "information_schema", name: "tables" },
    { schema: "gold", name: "revenue" },
    { schema: "crm", name: "contacts" },
    { schema: "silver", name: "sales" },
  ];

  it("come finished first and without havn's own bookkeeping", () => {
    const { groups, hidden } = tablesBySchema(tables);
    expect(Object.keys(groups)).toEqual(["gold", "silver", "landing", "crm"]);
    expect(hidden).toBe(2);
  });

  it("include the bookkeeping last when it is asked for", () => {
    const { groups, hidden } = tablesBySchema(tables, { system: true });
    expect(Object.keys(groups)).toEqual(["gold", "silver", "landing", "crm", "_havn", "information_schema"]);
    expect(hidden).toBe(0);
  });
});

describe("the SQL of a visual widget", () => {
  const table = { schema: "silver", name: "sales_invoices" };
  const columns = [col("customer_name"), col("amount_ex_vat", "DECIMAL(18,2)")];

  it("sorts a column that is added up by its sum", () => {
    const sql = buildSQL({ table, columns, aggregations: { amount_ex_vat: "SUM" }, filters: [], orderBy: [{ column: "amount_ex_vat", dir: "DESC" }], limit: 10 });
    expect(sql).toContain("GROUP BY customer_name");
    expect(sql).toContain("ORDER BY SUM(amount_ex_vat) DESC");
  });

  it("sorts plain rows by the column itself", () => {
    const sql = buildSQL({ table, columns, aggregations: {}, filters: [], orderBy: [{ column: "amount_ex_vat", dir: "DESC" }], limit: null });
    expect(sql).toContain("ORDER BY amount_ex_vat DESC");
    expect(sql).not.toContain("GROUP BY");
  });
});
