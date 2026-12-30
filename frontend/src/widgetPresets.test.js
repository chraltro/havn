import { describe, expect, it } from "vitest";
import { amountColumn, categoryColumn, periodColumn, tablesBySchema, usualAggregation } from "./widgetPresets";
import { buildSQL, namesInResult, resultNames } from "./widgetEditor/query";
import { builtLabel, readable } from "./charts/columns";
import { displayNames } from "./charts/SavedChart";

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

describe("the date a new widget follows the period by", () => {
  const isDate = (c) => /^(DATE|TIMESTAMP)/.test(c.type);

  it("is the one date that says when something happened", () => {
    const invoices = [col("invoice_date", "DATE"), col("_loaded_at", "TIMESTAMP"), col("updated_at", "TIMESTAMP"), col("amount", "DECIMAL")];
    expect(periodColumn(invoices, isDate).name).toBe("invoice_date");
  });

  it("is not guessed among several, or taken from when a row was loaded", () => {
    expect(periodColumn([col("invoice_date", "DATE"), col("due_date", "DATE")], isDate)).toBeNull();
    expect(periodColumn([col("created_at", "TIMESTAMP"), col("synced", "TIMESTAMP")], isDate)).toBeNull();
    expect(periodColumn([col("amount", "DECIMAL")], isDate)).toBeNull();
    // The month of a date is that date once more, and no second one to choose between.
    expect(periodColumn([col("invoice_date", "DATE"), col("invoice_month", "DATE")], isDate).name).toBe("invoice_date");
    expect(periodColumn([col("order_month", "DATE")], isDate).name).toBe("order_month");
    expect(periodColumn([col("invoice_date", "DATE"), col("due_month", "DATE")], isDate)).toBeNull();
  });
});

describe("what the columns of a built widget are called", () => {
  const built = {
    columns: [col("invoice_date", "DATE"), col("customer_name"), col("amount_ex_vat", "DECIMAL(18,2)"), col("invoice_id")],
    aggregations: { amount_ex_vat: "SUM", invoice_id: "COUNT_DISTINCT" },
    dateGrouping: { invoice_date: "month" },
    calculatedFields: [{ name: "margin", expression: "SUM(a) - SUM(b)" }, { name: "", expression: "1" }],
  };

  it("are known by the names the rows have them under", () => {
    expect(resultNames(built)).toEqual([
      ["invoice_date", "invoice_date_month"],
      ["customer_name", "customer_name"],
      ["amount_ex_vat", "amount_ex_vat_sum"],
      ["invoice_id", "invoice_id_count_distinct"],
      ["margin", "margin"],
    ]);
    // A number beside a date that is grouped is added up, though nobody said so.
    expect(resultNames({ ...built, aggregations: {} })[2]).toEqual(["amount_ex_vat", "amount_ex_vat_sum"]);
  });

  it("a name typed for a column reaches the column that is added up", () => {
    expect(namesInResult(built, { amount_ex_vat: "Sales", customer_name: "Customer", gone: "x" })).toEqual({
      amount_ex_vat_sum: "Sales",
      customer_name: "Customer",
    });
  });

  it("read as words where nobody has named them", () => {
    expect(readable("amount_ex_vat")).toBe("Amount ex vat");
    expect(readable("customerName")).toBe("Customer Name");
    expect(builtLabel("amount_ex_vat_sum")).toBe("Amount ex vat");
    expect(builtLabel("amount_avg")).toBe("Average amount");
    expect(builtLabel("invoice_id_count_distinct", "nb")).toBe("Antall ulike invoice id");
    expect(builtLabel("invoice_date_month", "nb")).toBe("Invoice date");
    expect(builtLabel("customer_name")).toBe("Customer name");
  });

  it("only a widget of the builder has its names read that way", () => {
    const columns = ["customer_name", "amount_ex_vat_sum"];
    expect(displayNames(columns, { _visual: { table: {}, columnDisplayNames: { amount_ex_vat_sum: "Sales" } } })).toEqual(["Customer name", "Sales"]);
    expect(displayNames(columns, { _visual: { table: {} } }, "nb")).toEqual(["Customer name", "Amount ex vat"]);
    expect(displayNames(columns, {})).toEqual(columns);
  });
});

it("adds a number up when it is chosen, unless a sum says nothing", () => {
  expect(["actual_tnok", "belop", "antall", "month_total"].map(usualAggregation)).toEqual(["SUM", "SUM", "SUM", "SUM"]);
  expect(["margin_pct", "unit_price"].map(usualAggregation)).toEqual(["AVG", "AVG"]);
  expect(["order_id", "konto", "year", "customer_no", "kundenr"].map(usualAggregation)).toEqual(["", "", "", "", ""]);
});
