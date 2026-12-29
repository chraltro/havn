/*
 * The columns somebody can pick from, by table. havn's own tables are not
 * among them, and those of the tables in use come first.
 */

const HAVNS = new Set(["_havn", "information_schema"]);
const plain = /^[A-Za-z_][A-Za-z0-9_]*$/;
const quoted = (name) => (plain.test(name) ? name : `"${String(name).replaceAll('"', '""')}"`);

/** "gold.orders" of a column from the server's list. */
export const tableOf = (column) => `${column.schema}.${column.table}`;

/** `[{table, used, columns}]`: the tables in `used` first, then the others by name. */
export function byTable(columns, used = [], search = "") {
  const inUse = new Set(used.map((t) => t.toLowerCase()));
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const tables = new Map();
  for (const c of columns) {
    if (HAVNS.has(c.schema)) continue;
    const table = tableOf(c);
    const text = `${table}.${c.name}`.toLowerCase();
    if (!words.every((w) => text.includes(w))) continue;
    if (!tables.has(table)) tables.set(table, { table, used: inUse.has(table.toLowerCase()), columns: [] });
    tables.get(table).columns.push(c);
  }
  return [...tables.values()].sort((a, b) => b.used - a.used || a.table.localeCompare(b.table));
}

/** The query for the values a filter on the column can have. */
export const valuesOf = (table, column) =>
  `SELECT DISTINCT ${quoted(column)} FROM ${table.split(".").map(quoted).join(".")} ORDER BY 1`;

/** The table a values query of the shape above reads, null for one somebody wrote. */
export function tableInValues(sql, column) {
  const found = /^SELECT DISTINCT .+ FROM ([^\s]+) ORDER BY 1$/.exec(String(sql ?? "").trim());
  return found && valuesOf(found[1], column) === String(sql).trim() ? found[1] : null;
}
